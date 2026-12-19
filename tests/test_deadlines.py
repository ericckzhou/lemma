"""Model-free deadline and cancellation tests through the MCP handler."""

import time
from threading import Event

import anyio
import httpx
import pytest
from conftest import FakeModel, answer, finding
from mcp import types
from mcp.shared.exceptions import McpError
from mcp.shared.memory import create_connected_server_and_client_session as connect

from lemma import evidence, inference, server, workspace


EMPTY_ANSWER = answer(finding(status="insufficient", evidence=[]))


async def call(client, repo):
    result = await client.call_tool("investigate", {"root": str(repo), "questions": ["What is the timeout?"]})
    assert not result.isError, result.content
    return result.structuredContent


async def cancel(client, request_id):
    await client.send_notification(types.ClientNotification(types.CancelledNotification(
        params=types.CancelledNotificationParams(requestId=request_id))))


def assert_timed_out(report):
    assert report["outcome"] == "limit_time"
    assert report["unanswered"] == [1]
    assert not report["references_valid"] and report["findings"] == []


def test_mcp_structural_rejection_releases_admission(repo, settings, monkeypatch):
    monkeypatch.setattr(inference, "MAX_JSON_CONTAINER_ENTRIES", 2)
    settings.limits.inference_retries = 1
    dispatched = 0
    closed = False

    class RejectedBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"[1,2,3]"

        async def aclose(self):
            nonlocal closed
            closed = True

    def handler(request):
        nonlocal dispatched
        if request.url.path == "/v1/models":  # capacity discovery: metadata, not an inference dispatch
            return httpx.Response(404)
        dispatched += 1
        if dispatched == 1:
            return httpx.Response(200, stream=RejectedBody())
        assert closed
        return httpx.Response(200, json={"choices": [{"message": {"content": EMPTY_ANSWER}}]})

    async def run():
        adapter = inference.OpenAICompatible(settings.inference, httpx.MockTransport(handler))
        try:
            with anyio.fail_after(5):
                async with connect(server.build(settings, adapter)) as client:
                    rejected = await call(client, repo)
                    assert rejected["outcome"] == "inference_error" and dispatched == 1
                    assert (await call(client, repo))["outcome"] == "done"
                    assert dispatched == 2
        finally:
            await adapter.aclose()

    anyio.run(run)


def test_deadline_covers_root_access_queue_and_cleanup(repo, settings, monkeypatch):
    async def run():
        root_entered = anyio.Event()
        release_root = Event()
        calls = 0
        real_open = workspace._filesystem.open_root

        def open_root(path):
            nonlocal calls
            calls += 1
            if calls == 1:
                anyio.from_thread.run_sync(root_entered.set)
                assert release_root.wait(4), "test did not release root open"
            return real_open(path)

        monkeypatch.setattr(workspace._filesystem, "open_root", open_root)
        model = FakeModel(EMPTY_ANSWER)
        settings.limits.max_seconds = 0.35
        first_finished = anyio.Event()
        third_finished = anyio.Event()

        async def first(client):
            assert_timed_out(await call(client, repo))
            first_finished.set()

        async def third(client):
            assert (await call(client, repo))["outcome"] == "done"
            third_finished.set()

        async with connect(server.build(settings, model)) as client:
            async with anyio.create_task_group() as tasks:
                try:
                    with anyio.fail_after(3):
                        tasks.start_soon(first, client)
                        await root_entered.wait()
                        settings.limits.max_seconds = 0.075
                        assert_timed_out(await call(client, repo))
                        await first_finished.wait()  # root IO is still blocked
                        assert calls == 1 and not model.seen
                        settings.limits.max_seconds = 2
                        tasks.start_soon(third, client)
                        await anyio.wait_all_tasks_blocked()
                        assert calls == 1 and not third_finished.is_set()
                        release_root.set()
                        await third_finished.wait()
                        assert calls == 2 and len(model.seen) == 1
                finally:
                    release_root.set()

    anyio.run(run)


@pytest.mark.parametrize("failure", [None, inference.Unavailable("connection failed before dispatch")])
def test_late_completion_or_connection_failure_cannot_answer_or_retry(repo, settings, failure):
    class LateModel(FakeModel):
        async def complete(self, prompt, max_tokens, deadline):
            self.seen.append(self.prepared_messages)
            deadline.expires = time.monotonic() - 1  # expire without yielding to the timer
            if failure is not None:
                raise failure
            return inference.Completion(inference.Message("assistant", EMPTY_ANSWER))

    async def run():
        model = LateModel()
        settings.limits.inference_retries = 1
        async with connect(server.build(settings, model)) as client:
            assert_timed_out(await call(client, repo))
        assert len(model.seen) == 1

    anyio.run(run)


def test_expiry_during_verification_discards_partial_findings(repo, settings, monkeypatch):
    async def run():
        verifying = anyio.Event()
        release_verification = Event()
        finished = []
        original = evidence.Verifier.check

        def check(verifier, citation):
            if citation.line == 7:
                anyio.from_thread.run_sync(verifying.set)
                assert release_verification.wait(4), "test did not release verification"
            checked = original(verifier, citation)
            finished.append(checked)
            return checked

        monkeypatch.setattr(evidence.Verifier, "check", check)
        refs = [{"file": "src/app.py", "line": n} for n in (3, 7)]
        model = FakeModel([("Read", {"path": "src/app.py"})], answer(finding(evidence=refs)))
        settings.limits.max_seconds = 0.35

        async def check_report(client):
            assert_timed_out(await call(client, repo))

        async with connect(server.build(settings, model)) as client:
            try:
                with anyio.fail_after(3):
                    async with anyio.create_task_group() as tasks:
                        tasks.start_soon(check_report, client)
                        await verifying.wait()
                        assert len(finished) == 1 and finished[0].valid
                # The request group exited while verification was still blocked.
                assert len(finished) == 1
            finally:
                release_verification.set()

    anyio.run(run)


def test_mcp_cancellation_keeps_admission_until_http_cleanup(repo, settings):
    async def run():
        reading = anyio.Event()
        closing = anyio.Event()
        release_close = anyio.Event()
        cancelled_first = anyio.Event()
        cancelled_queued = anyio.Event()
        completed_next = anyio.Event()
        requests = 0

        class ResponseBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                reading.set()
                await anyio.sleep_forever()
                yield b""  # an async iterator whose body never completes

            async def aclose(self):
                closing.set()
                await release_close.wait()

        async def handle(request):
            nonlocal requests
            if request.url.path == "/v1/models":  # capacity discovery: metadata, not an inference dispatch
                return httpx.Response(404)
            requests += 1
            if requests == 1:
                return httpx.Response(200, stream=ResponseBody())
            return httpx.Response(200, json={"choices": [{"message": {"content": EMPTY_ANSWER}}]})

        async def cancelled_call(client, finished):
            with pytest.raises(McpError):
                await call(client, repo)
            finished.set()

        async def next_call(client):
            assert (await call(client, repo))["outcome"] == "done"
            completed_next.set()

        adapter = inference.OpenAICompatible(settings.inference, httpx.MockTransport(handle))
        try:
            async with connect(server.build(settings, adapter)) as client:
                async with anyio.create_task_group() as tasks:
                    try:
                        with anyio.fail_after(3):
                            request_id = client._request_id
                            tasks.start_soon(cancelled_call, client, cancelled_first)
                            await reading.wait()
                            queued_id = client._request_id
                            tasks.start_soon(cancelled_call, client, cancelled_queued)
                            await anyio.wait_all_tasks_blocked()
                            await cancel(client, queued_id)
                            await cancelled_queued.wait()
                            assert requests == 1
                            await cancel(client, request_id)
                            await cancelled_first.wait()
                            await closing.wait()
                            tasks.start_soon(next_call, client)
                            await anyio.wait_all_tasks_blocked()
                            assert requests == 1 and not completed_next.is_set()
                            release_close.set()
                            await completed_next.wait()
                            assert requests == 2
                    finally:
                        release_close.set()
        finally:
            await adapter.aclose()

    anyio.run(run)


def test_mcp_shutdown_cancels_active_http_and_closes_owned_client(repo, settings, monkeypatch):
    async def run():
        reading = anyio.Event()
        response_closed = anyio.Event()
        client_closed = anyio.Event()

        class HangingBody(httpx.AsyncByteStream):
            async def __aiter__(self):
                reading.set()
                await anyio.sleep_forever()
                yield b""

            async def aclose(self):
                response_closed.set()

        class Transport(httpx.MockTransport):
            async def aclose(self):
                assert response_closed.is_set()
                client_closed.set()

        adapter = inference.OpenAICompatible(settings.inference, Transport(lambda _: httpx.Response(200, stream=HangingBody())))
        monkeypatch.setattr(server.inference, "make", lambda _: adapter)

        async def request(client):
            try:
                await call(client, repo)
            except (McpError, anyio.ClosedResourceError, anyio.EndOfStream):
                return

        with anyio.fail_after(3):
            async with anyio.create_task_group() as tasks:
                async with connect(server.build(settings)) as client:
                    tasks.start_soon(request, client)
                    await reading.wait()
                assert response_closed.is_set() and client_closed.is_set()
                tasks.cancel_scope.cancel()

    anyio.run(run)


def test_trickling_response_hits_absolute_deadline_and_closes(repo, settings):
    async def run():
        closed = anyio.Event()
        chunks = 0

        class Trickle(httpx.AsyncByteStream):
            async def __aiter__(self):
                nonlocal chunks
                while True:
                    chunks += 1
                    yield b" "
                    await anyio.sleep(0.01)

            async def aclose(self):
                closed.set()

        adapter = inference.OpenAICompatible(settings.inference, httpx.MockTransport(lambda _: httpx.Response(200, stream=Trickle())))
        settings.limits.max_seconds = 0.30
        try:
            async with connect(server.build(settings, adapter)) as client:
                with anyio.fail_after(3):
                    assert_timed_out(await call(client, repo))
                    await closed.wait()
                    assert chunks > 1
        finally:
            await adapter.aclose()

    anyio.run(run)


def test_deadline_disconnects_a_real_httpx_socket_from_a_local_stub(repo, settings):
    async def run():
        disconnected = anyio.Event()
        received_request = anyio.Event()

        async def serve(stream):
            async with stream:
                request = b""
                while True:
                    try:
                        while b"\r\n\r\n" not in request:
                            request += await stream.receive()
                    except anyio.EndOfStream:
                        if request:
                            raise
                        return  # the client closed a discovery connection; inference uses another
                    headers, body = request.split(b"\r\n\r\n", 1)
                    if not headers.startswith(b"GET /v1/models "):
                        break
                    # Capacity discovery: answer it and keep the connection for the inference request.
                    await stream.send(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                    request = body
                length = next(int(line.split(b":", 1)[1]) for line in headers.lower().split(b"\r\n")
                              if line.startswith(b"content-length:"))
                while len(body) < length:
                    body += await stream.receive()
                received_request.set()
                await stream.send(b"HTTP/1.1 200 OK\r\nContent-Length: 4096\r\n\r\n{")
                with pytest.raises((anyio.EndOfStream, anyio.BrokenResourceError)):
                    await stream.receive()
                disconnected.set()

        listener = await anyio.create_tcp_listener(local_host="127.0.0.1")
        port = listener.extra(anyio.abc.SocketAttribute.local_port)
        settings.inference.base_url = f"http://127.0.0.1:{port}"
        settings.limits.max_seconds = 0.5
        async with listener, anyio.create_task_group() as tasks:
            tasks.start_soon(listener.serve, serve)
            try:
                with anyio.fail_after(3):
                    async with connect(server.build(settings)) as client:
                        assert_timed_out(await call(client, repo))
                        assert received_request.is_set()
                        await disconnected.wait()
            finally:
                tasks.cancel_scope.cancel()

    anyio.run(run)

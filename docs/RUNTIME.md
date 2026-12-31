# Runtime worktree

Keep the installed worker in a detached worktree with its own virtual
environment. Switching branches in the development checkout then leaves
the worker on its selected commit.

## Install

Start in the development checkout with local `main` at the approved commit.
Record the SHA printed by the first command. Replace placeholders before use.

```sh
git rev-parse main
git worktree add --detach "<projects>/lemma-runtime" main
cd "<projects>/lemma-runtime"
uv sync --locked --no-dev
```

Set the MCP client's command to the full path of the runtime executable,
`<projects>/lemma-runtime/.venv/Scripts/lemma-mcp.exe` on Windows or
`<projects>/lemma-runtime/.venv/bin/lemma-mcp` on POSIX.

## Verify

Run that exact executable with `--version` after every install, update or
rollback. Require the expected SHA and `clean` before using it. Running MCP
servers keep old code until their client restarts them. Restart each client's
Lemma server and check the next report's `stats.lemma_git_sha` and
`stats.lemma_git_dirty` against the expected SHA and `false`.

## Update or roll back

Stop the worker through its client. In the runtime worktree, check that
`git status --porcelain` is empty and save `git rev-parse HEAD` for rollback.
For an update, record the new approved `git rev-parse main` and run
`git switch --detach main`. For rollback, run
`git switch --detach <previous-sha>` with the saved commit. In either case
run `uv sync --locked --no-dev` there and repeat verification.

"""Check licensing metadata and payload in both Python distributions."""
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
import sys
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LICENSE_FILES = ["LICENSE","THIRD_PARTY_NOTICES.md"]
SOURCE_FILES = {".gitignore", "pyproject.toml", "README.md", "PKG-INFO", *LICENSE_FILES}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_metadata(data):
    metadata = BytesParser().parsebytes(data)
    require(metadata["Name"] == "lemma-mcp", "wrong project name in package metadata")
    require(metadata["License-Expression"] == "Apache-2.0", "wrong or missing SPDX expression")
    require(
        set(metadata.get_all("License-File", [])) == set(LICENSE_FILES),
        "metadata must declare every required license and notice file",
    )


def check_legal_files(read, prefix):
    for name in LICENSE_FILES:
        published = read(f"{prefix}{name}").replace(b"\r\n", b"\n")
        expected = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        require(bool(expected.strip()) and published == expected, f"missing or altered {name}")


def check_wheel(path):
    with zipfile.ZipFile(path) as wheel:
        files = [name for name in wheel.namelist() if not name.endswith("/")]
        (metadata_path,) = (name for name in files if name.endswith(".dist-info/METADATA"))
        dist_info = metadata_path.removesuffix("METADATA")
        require("lemma/__init__.py" in files, "application package is missing from the wheel")
        require(
            all(name.startswith((dist_info, "lemma/")) for name in files),
            "wheel contains files outside the application package and its metadata",
        )
        check_metadata(wheel.read(metadata_path))
        check_legal_files(wheel.read, f"{dist_info}licenses/")


def check_sdist(path):
    with tarfile.open(path, "r:gz") as sdist:
        files = [member for member in sdist.getmembers() if not member.isdir()]
        (metadata_path,) = (
            member.name for member in files
            if len(PurePosixPath(member.name).parts) == 2 and member.name.endswith("/PKG-INFO")
        )
        root = metadata_path.removesuffix("PKG-INFO")
        require(
            all(
                member.isfile() and member.name.startswith(root)
                and (
                    member.name.removeprefix(root) in SOURCE_FILES
                    or (member.name.startswith(f"{root}src/lemma/") and member.name.endswith(".py"))
                )
                for member in files
            ),
            "source distribution contains files outside the source allowlist",
        )

        def read(name):
            with sdist.extractfile(name) as stream:
                return stream.read()

        check_metadata(read(metadata_path))
        check_legal_files(read, root)


if __name__ == "__main__":
    dist = Path(sys.argv[1])
    (wheel,) = dist.glob("*.whl")
    (sdist,) = dist.glob("*.tar.gz")
    check_wheel(wheel)
    check_sdist(sdist)
    print(f"Verified {wheel.name} and {sdist.name}")

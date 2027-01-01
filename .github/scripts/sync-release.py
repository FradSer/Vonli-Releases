"""Verify public Vonli downloads and synchronize release metadata."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import is_zipfile

REPO = "FradSer/Vonli-Releases"
REPO_ID = 1519606116
OWNER_ID = 1439628
TAGGER_EMAIL = "1439628+FradSer@users.noreply.github.com"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
DOWNLOAD_HOSTS = {"github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
VERSION = r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}"
BUILD = r"[1-9][0-9]{0,9}"
DIGEST = r"[0-9a-f]{64}"
OBJECT_ID = r"[0-9a-f]{40}"
TAG = re.compile(rf"v(?P<version>{VERSION})-(?P<build>{BUILD})")
MAX_IMAGE_SIZE = 128 * 1024 * 1024
BUNDLE_ID = "vonli.frad.me"
TEAM_ID = "GTL29ANKNP"
README = Path("README.md")
BUG_FORM = Path(".github/ISSUE_TEMPLATE/01-bug.yml")
MANIFEST = Path("latest.json")
HOMEPAGE = Path("website/index.html")
METADATA_FILES = (README, BUG_FORM, MANIFEST, HOMEPAGE)
SOURCE_SUFFIXES = {".swift", ".swiftinterface", ".metal", ".air", ".mm", ".cpp", ".h", ".hpp", ".p8", ".p12", ".pem"}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class DownloadRedirects(HTTPRedirectHandler):
    max_redirections = 3
    max_repeats = 1

    def __init__(self, allowed_hosts: set[str]):
        self.allowed_hosts = allowed_hosts

    def check_url(self, url: str) -> None:
        address = urlsplit(url)
        require(
            address.scheme == "https"
            and address.hostname in self.allowed_hosts
            and address.port in (443, None)
            and address.username is None
            and address.password is None
            and not address.fragment,
            "Unexpected download host or scheme",
        )

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def anonymous_request(url: str):
    redirects = DownloadRedirects(DOWNLOAD_HOSTS)
    redirects.check_url(url)
    opener = build_opener(redirects)
    req = Request(url, headers={"User-Agent": "Vonli-release-sync", "Accept-Encoding": "identity"})
    return opener.open(req, timeout=40)


def read_api(path: str) -> dict:
    # Use the job's repository quota for metadata, never the runner's shared IP quota.
    require(
        path in {"", "/releases/latest"}
        or re.fullmatch(rf"/git/(?:ref/tags/{TAG.pattern}|tags/{OBJECT_ID})", path),
        "Unexpected metadata endpoint",
    )
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "-H", "X-GitHub-Api-Version: 2026-03-10",
         f"repos/{REPO}{path}"],
        capture_output=True, check=True, timeout=40,
    )
    require(len(result.stdout) <= 512 * 1024, "GitHub API response exceeds its limit")
    return json.loads(result.stdout)


def image_name(version: str, build: int) -> str:
    return f"Vonli-{version}-{build}-arm64.dmg"


def image_url(version: str, build: int) -> str:
    return f"{DOWNLOAD_PREFIX}v{version}-{build}/{image_name(version, build)}"


def read_release() -> tuple[dict, dict]:
    repository = read_api("")
    require(
        repository["id"] == REPO_ID and repository["full_name"] == REPO
        and repository["owner"]["id"] == OWNER_ID and repository["private"] is False
        and repository["default_branch"] == "main",
        "Unexpected public release repository",
    )

    release = read_api("/releases/latest")
    tag = TAG.fullmatch(release["tag_name"])
    require(
        tag and release["draft"] is False and release["prerelease"] is False
        and type(release["id"]) is int and release["id"] > 0
        and release["published_at"] and release["html_url"] == f"https://github.com/{REPO}/releases/tag/{tag[0]}",
        "Expected a stable, published release with a Vonli version tag",
    )
    version, build = tag["version"], int(tag["build"])
    dmg = image_name(version, build)
    checksum = f"{dmg}.sha256"
    assets = release["assets"]
    require(len(assets) == 2 and {a["name"] for a in assets} == {dmg, checksum},
            "Expected exactly the DMG and its checksum")
    by_name = {asset["name"]: asset for asset in assets}
    base_url = image_url(version, build)
    for name, url in ((dmg, base_url), (checksum, f"{base_url}.sha256")):
        asset = by_name[name]
        max_size = MAX_IMAGE_SIZE if name == dmg else 256
        require(
            asset["state"] == "uploaded" and asset["browser_download_url"] == url
            and type(asset["size"]) is int and 0 < asset["size"] <= max_size
            and re.fullmatch(rf"sha256:{DIGEST}", asset["digest"] or ""),
            "Invalid GitHub release asset metadata",
        )
    dmg_asset, checksum_asset = by_name[dmg], by_name[checksum]
    info = {
        "version": version,
        "build": build,
        "size": dmg_asset["size"],
        "sha256": dmg_asset["digest"][7:],
    }
    return info, {"release_id": release["id"], "tag": tag[0], "dmg": dmg_asset, "checksum": checksum_asset}


def verify_release_tag(name: str, dmg_sha256: str) -> str:
    ref = read_api(f"/git/ref/tags/{name}")
    target = ref["object"]
    tag_sha = target["sha"]
    require(
        ref["ref"] == f"refs/tags/{name}" and target["type"] == "tag" and re.fullmatch(OBJECT_ID, tag_sha),
        "Expected an annotated release tag",
    )
    tag = read_api(f"/git/tags/{tag_sha}")
    require(
        tag["sha"] == tag_sha and tag["tag"] == name
        and tag["object"]["type"] == "commit" and re.fullmatch(OBJECT_ID, tag["object"]["sha"]),
        "Release tag must point directly to a commit",
    )
    require(tag["tagger"]["email"] == TAGGER_EMAIL, "Unexpected release tagger")
    verification = tag["verification"]
    require(
        verification["verified"] is True and verification["reason"] == "valid"
        and (verification["signature"] or "").startswith(("-----BEGIN SSH SIGNATURE-----", "-----BEGIN PGP SIGNATURE-----")),
        "GitHub did not verify the release tag signature",
    )
    # The signed payload excludes any material after the signature.
    message = verification["payload"].partition("\n\n")[2]
    digests = [line for line in message.split("\n") if line.startswith("SHA-256 ")]
    require(digests == [f"SHA-256 {dmg_sha256}"], "Signed release tag does not identify the DMG SHA-256")
    return tag_sha


def canonical_build(info: dict) -> tuple[int, ...]:
    require(
        set(info) == {"version", "build", "size", "sha256"}
        and isinstance(info["version"], str) and re.fullmatch(VERSION, info["version"])
        and type(info["build"]) is int and re.fullmatch(BUILD, str(info["build"]))
        and type(info["size"]) is int and 0 < info["size"] <= MAX_IMAGE_SIZE
        and isinstance(info["sha256"], str) and re.fullmatch(DIGEST, info["sha256"]),
        "Invalid latest.json format",
    )
    return (*map(int, info["version"].split(".")), info["build"])


def download(asset: dict, path: Path) -> None:
    digest = hashlib.sha256()
    total = 0
    with anonymous_request(asset["browser_download_url"]) as response, path.open("xb") as destination:
        require(response.status == 200, "The public asset is unavailable")
        DownloadRedirects(DOWNLOAD_HOSTS).check_url(response.geturl())
        for chunk in iter(lambda: response.read(1024 * 1024), b""):
            total += len(chunk)
            require(total <= asset["size"], "Downloaded asset exceeds the published size")
            digest.update(chunk)
            destination.write(chunk)
    require(
        total == asset["size"] and "sha256:" + digest.hexdigest() == asset["digest"],
        "Downloaded asset does not match the published size and SHA-256",
    )


def verify_image(dmg: Path, info: dict, temporary: Path) -> None:
    require(not is_zipfile(dmg), "Expected a disk image, not a ZIP archive")
    signer = (f'anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists '
              f'and certificate leaf[subject.OU] = "{TEAM_ID}"')
    subprocess.run(["/usr/bin/codesign", "--verify", "--strict",
                    f'-R=identifier "{BUNDLE_ID}.dmg" and {signer}', dmg], check=True)
    subprocess.run(["/usr/bin/xcrun", "stapler", "validate", dmg], check=True)
    subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "open",
                    "--context", "context:primary-signature", dmg], check=True)
    mount = temporary / "mounted"
    subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse",
                    "-noautoopen", "-mountpoint", mount, dmg], check=True, stdout=subprocess.DEVNULL)
    try:
        app = mount / "Vonli.app"
        applications = mount / "Applications"
        require(
            app.is_dir() and not app.is_symlink() and applications.is_symlink()
            and applications.readlink() == Path("/Applications")
            and {entry.name for entry in mount.iterdir()} <= {"Vonli.app", "Applications", ".DS_Store"},
            "Unexpected installation image contents",
        )
        bundle = plistlib.loads((app / "Contents/Info.plist").read_bytes())
        require(
            bundle["CFBundleIdentifier"] == BUNDLE_ID and bundle["CFBundleExecutable"] == "Vonli"
            and bundle["CFBundlePackageType"] == "APPL" and bundle["CFBundleShortVersionString"] == info["version"]
            and bundle["CFBundleVersion"] == str(info["build"]),
            "The app bundle does not match the release tag",
        )
        require(
            all(not p.is_symlink() and p.suffix.lower() not in SOURCE_SUFFIXES for p in app.rglob("*")),
            "Unexpected link, source file or private material in the app",
        )
        executable = app / "Contents/MacOS/Vonli"
        architectures = subprocess.check_output(["/usr/bin/lipo", "-archs", executable], text=True).strip()
        require(architectures == "arm64", "Expected an arm64 executable")
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict",
                        f'-R=identifier "{BUNDLE_ID}" and {signer}', app], check=True)
        subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute", app], check=True)
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", mount], check=True, stdout=subprocess.DEVNULL)


def verify(event: str, github_output: Path) -> None:
    info, release = read_release()
    if event == "release":
        payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
        require(payload["action"] == "published", "Expected a release publication event")
        # GitHub's latest endpoint can briefly lag a publication.
        for delay in (3, 6, 12):
            if payload["release"]["id"] == release["release_id"]:
                break
            time.sleep(delay)
            info, release = read_release()
        require(payload["release"]["id"] == release["release_id"],
                "Published event does not match the latest stable release")
    tag_sha = verify_release_tag(release["tag"], info["sha256"])
    os.environ.pop("GH_TOKEN", None)
    with tempfile.TemporaryDirectory() as directory:
        temporary = Path(directory)
        dmg = temporary / release["dmg"]["name"]
        checksum = temporary / release["checksum"]["name"]
        download(release["dmg"], dmg)
        download(release["checksum"], checksum)
        expected_checksum = f"{info['sha256']}  {dmg.name}\n".encode("ascii")
        require(checksum.read_bytes() == expected_checksum, "The published checksum does not identify the DMG")
        verify_image(dmg, info, temporary)
    with github_output.open("a", encoding="utf-8") as output:
        print("metadata=" + json.dumps(info, separators=(",", ":")), file=output)
        print(f"release_id={int(release['release_id'])}", file=output)
        print("checksum_digest=" + release["checksum"]["digest"], file=output)
        print("tag_sha=" + tag_sha, file=output)
    print(f"Verified public Vonli {info['version']} ({info['build']}) on GitHub")


def website_fields(info: dict) -> tuple[str, ...]:
    version, build = info["version"], info["build"]
    link = image_url(version, build)
    return (
        f'href="{link}"',
        f'href="{link}.sha256"',
        f"Vonli {version} ({build})",
        f"Vonli {version} · Build {build}",
        f'{info["size"] / 1_000_000:.2f} MB</p>',
        f'<code>{info["sha256"]}</code>',
    )


def render(info: dict) -> None:
    candidate = canonical_build(info)
    current = json.loads(MANIFEST.read_text(encoding="utf-8"))
    current_build = canonical_build(current)
    require(candidate >= current_build, "A release cannot replace newer download metadata")
    require(candidate != current_build or info == current, "Published build metadata changed")

    # Only replace fields that still match the last verified manifest.
    homepage = HOMEPAGE.read_text(encoding="utf-8")
    for old, new in zip(website_fields(current), website_fields(info), strict=True):
        require(homepage.count(old) == 1, "The website does not match latest.json")
        homepage = homepage.replace(old, new)

    readme = README.read_text(encoding="utf-8")
    version, build = info["version"], info["build"]
    labels = ("下载 Mac 版", "Download the signed and notarized DMG")
    for label in labels:
        link_pattern = (rf"\[{re.escape(label)}\]\({re.escape(DOWNLOAD_PREFIX)}v({VERSION})-({BUILD})/"
                        rf"Vonli-\1-\2-arm64\.dmg\)")
        matches = list(re.finditer(link_pattern, readme))
        require(len(matches) == 1, f"Expected one versioned download link for {label}")
        previous = matches[0]
        readme_build = (*map(int, previous[1].split(".")), int(previous[2]))
        require(candidate >= readme_build, "A release cannot replace a newer README download")
        link = f"[{label}]({image_url(version, build)})"
        readme = readme[:previous.start()] + link + readme[previous.end():]

    # Keep the build label and its checksum next to the primary download link.
    latest = f"https://github.com/{REPO}/releases/latest"
    tags_url = f"https://github.com/{REPO}/tags"
    tag_link = f" · [验证标签签名]({tags_url})"
    combined = f"[版本说明与校验文件]({latest})"
    summary = (f"[{version} (Build {build})]({latest}) · "
               f"[SHA-256]({image_url(version, build)}.sha256){tag_link}")
    published = (rf"\[{VERSION} \(Build {BUILD}\)\]\({re.escape(latest)}\) · "
                 rf"\[SHA-256\]\({re.escape(DOWNLOAD_PREFIX)}v{VERSION}-{BUILD}/"
                 rf"Vonli-{VERSION}-{BUILD}-arm64\.dmg\.sha256\)(?:{re.escape(tag_link)})?")
    formats = (re.escape(combined), published)
    readme, count = re.subn("|".join(formats), lambda _: summary, readme)
    require(count == 1, "Expected one release summary in the README")
    heading = "## Downloads and support\n\n"
    verify_link = f"[Verify the release tag signature]({tags_url}).\n\n"
    readme, count = re.subn(re.escape(heading) + f"(?:{re.escape(verify_link)})?", lambda _: heading + verify_link, readme)
    require(count == 1, "Expected one English download section in the README")

    template = BUG_FORM.read_text(encoding="utf-8")
    placeholder = rf"^( +placeholder: Vonli )({VERSION}) \(({BUILD})\)(, macOS [^\r\n]+)$"
    template, matches = re.subn(placeholder, lambda m: f"{m[1]}{version} ({build}){m[4]}", template, flags=re.M)
    require(matches == 1, "Expected one version example in the bug report template")

    README.write_text(readme, encoding="utf-8")
    BUG_FORM.write_text(template, encoding="utf-8")
    HOMEPAGE.write_text(homepage, encoding="utf-8")
    MANIFEST.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


def sync(metadata: str, release_id: str, checksum_digest: str, tag_sha: str) -> None:
    info = json.loads(metadata)
    candidate, fresh = read_release()
    require(
        info == candidate and release_id == str(fresh["release_id"])
        and checksum_digest == fresh["checksum"]["digest"],
        "Latest release changed since verification. Run the sync again.",
    )
    require(
        verify_release_tag(fresh["tag"], candidate["sha256"]) == tag_sha,
        "Release tag changed since verification. Run the sync again.",
    )
    render(info)


def commit_metadata(expected_head: str) -> None:
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    require(
        re.fullmatch(OBJECT_ID, expected_head) and head == expected_head,
        "The metadata checkout does not match the verified main commit",
    )
    status = subprocess.check_output(
        ["git", "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all"]
    )
    changed = {entry[3:] for entry in status.split(b"\0") if entry}
    allowed = {os.fsencode(path) for path in METADATA_FILES}
    require(changed <= allowed, "Unexpected changes outside the public release metadata")
    if not changed:
        print("Public release metadata is current.")
        return

    subprocess.run(["git", "diff", "--check", "HEAD", "--", *METADATA_FILES], check=True)
    additions = [
        {"path": str(path), "contents": base64.b64encode(path.read_bytes()).decode("ascii")}
        for path in METADATA_FILES if os.fsencode(path) in changed
    ]
    query = """
        mutation($input: CreateCommitOnBranchInput!) {
            createCommitOnBranch(input: $input) {
                commit { oid signature { isValid state wasSignedByGitHub } }
            }
        }
    """
    variables = {"input": {
        "branch": {"repositoryNameWithOwner": REPO, "branchName": "main"},
        "expectedHeadOid": expected_head,
        "message": {"headline": "Sync the verified Vonli release"},
        "fileChanges": {"additions": additions},
    }}
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"],
        input=json.dumps({"query": query, "variables": variables}), text=True, capture_output=True, check=True, timeout=40,
    )
    response = json.loads(result.stdout)
    require(not response.get("errors"), "GitHub rejected the metadata commit")
    commit = response["data"]["createCommitOnBranch"]["commit"]
    signature = commit["signature"]
    require(
        re.fullmatch(OBJECT_ID, commit["oid"]) and signature is not None
        and signature["isValid"] is True and signature["state"] == "VALID" and signature["wasSignedByGitHub"] is True,
        "GitHub did not report a verified signature for the metadata commit",
    )
    print(f"GitHub signed public release metadata commit {commit['oid']}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("--event", choices=["release", "workflow_dispatch"], required=True)
    verify_parser.add_argument("--github-output", type=Path, required=True)
    sync_parser = commands.add_parser("sync")
    sync_parser.add_argument("--commit-verified-main", metavar="SHA")
    args = parser.parse_args()
    try:
        if args.command == "verify":
            verify(args.event, args.github_output)
        else:
            sync(os.environ["VERIFIED_METADATA"], os.environ["VERIFIED_RELEASE_ID"],
                 os.environ["VERIFIED_CHECKSUM_DIGEST"], os.environ["VERIFIED_TAG_SHA"])
            if args.commit_verified_main is not None:
                commit_metadata(args.commit_verified_main)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        # Avoid exposing signed redirect query strings in workflow errors.
        if type(error) is ValueError:
            sys.exit(f"Release sync failed: {error}")
        sys.exit(f"Release sync failed: {type(error).__name__}")


if __name__ == "__main__":
    main()

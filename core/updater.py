import os
import sys
import re
import hashlib
import shutil
import tempfile
import subprocess
import requests
from PyQt6.QtCore import QThread, pyqtSignal
from core.env_utils import clean_subprocess_env

GITHUB_OWNER = "Bayborahan"
GITHUB_REPO = "Linux-AI-Builder"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"


def _get_base_dir():
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _normalize_version_str(raw):
    """Paket sürümünü (örn. 'v1.0.2', '1:1.0.2-1ubuntu1') temiz '1.0.2' biçimine çevirir."""
    txt = str(raw or "").strip().lstrip("vV")
    if ":" in txt:
        txt = txt.split(":", 1)[1]
    if "-" in txt:
        txt = txt.split("-", 1)[0]
    m = re.match(r'^(\d+(?:\.\d+){1,3})', txt)
    return m.group(1) if m else ""


def _get_installed_package_version():
    """Sistemde kurulu .deb veya .rpm paketinin gerçek sürüm numarasını okur."""
    if shutil.which("dpkg-query"):
        try:
            r = subprocess.run(
                ["dpkg-query", "-W", "-f=${Status}\t${Version}\n", "linux-ai-builder"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode == 0 and "install ok installed" in r.stdout:
                parts = r.stdout.strip().split("\t")
                if len(parts) >= 2:
                    v = _normalize_version_str(parts[1])
                    if v:
                        return v
        except Exception:
            pass

    if shutil.which("rpm"):
        try:
            r = subprocess.run(
                ["rpm", "-q", "--qf", "%{VERSION}", "linux-ai-builder"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode == 0:
                v = _normalize_version_str(r.stdout)
                if v:
                    return v
        except Exception:
            pass

    return ""


def _read_version_file():
    ver_path = os.path.join(_get_base_dir(), "VERSION")
    if os.path.exists(ver_path):
        try:
            with open(ver_path, "r", encoding="utf-8") as f:
                v = _normalize_version_str(f.read())
                if v:
                    return v
        except Exception:
            pass
    return ""


def _get_git_tag_version():
    base_dir = _get_base_dir()
    if not os.path.exists(os.path.join(base_dir, ".git")) or not shutil.which("git"):
        return ""
    try:
        r = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=base_dir, capture_output=True, text=True, timeout=2
        )
        if r.returncode == 0:
            v = _normalize_version_str(r.stdout)
            if v:
                return v
    except Exception:
        pass
    return ""


def get_current_version():
    """
    Sabit sürüm yerine çalışan kurulumun gerçek sürümünü dinamik olarak algılar:
    - Sistem paketi (.deb / .rpm): doğrudan dpkg/rpm veritabanından okur
    - Taşınabilir .tar.gz: paketin içine CI tarafından basılan VERSION dosyasından okur
    - Kaynak koddan çalışma (./run.sh): kurulu paket sürümü -> Git etiketi -> VERSION dosyası
    """
    is_frozen = getattr(sys, "frozen", False)
    exe_path = os.path.realpath(sys.executable) if sys.executable else ""

    if is_frozen:
        if exe_path.startswith(("/opt/linux-ai-builder", "/usr/")):
            pkg_ver = _get_installed_package_version()
            if pkg_ver:
                return pkg_ver
        file_ver = _read_version_file()
        if file_ver:
            return file_ver
        pkg_ver = _get_installed_package_version()
        if pkg_ver:
            return pkg_ver
        return "0.0.0"

    # Kaynak koddan çalıştırma (./run.sh)
    pkg_ver = _get_installed_package_version()
    if pkg_ver:
        return pkg_ver
    git_ver = _get_git_tag_version()
    if git_ver:
        return git_ver
    file_ver = _read_version_file()
    if file_ver:
        return file_ver
    return "0.0.0"


def parse_version(ver_str):
    nums = re.findall(r'\d+', str(ver_str or "0"))
    if not nums:
        return (0, 0, 0)
    parts = [int(n) for n in nums[:4]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def detect_preferred_package_format():
    """Sistemdeki kurulum tipini algılar: 'deb', 'rpm' veya 'tar.gz'."""
    is_frozen = getattr(sys, "frozen", False)
    if is_frozen:
        if shutil.which("dpkg-query"):
            try:
                r = subprocess.run(
                    ["dpkg-query", "-W", "-f=${Status}\n", "linux-ai-builder"],
                    capture_output=True, text=True, timeout=2, env=clean_subprocess_env(),
                )
                if r.returncode == 0 and "install ok installed" in (r.stdout or ""):
                    return "deb"
            except Exception:
                pass
        if shutil.which("rpm"):
            try:
                r = subprocess.run(
                    ["rpm", "-q", "linux-ai-builder"],
                    capture_output=True, timeout=2, env=clean_subprocess_env(),
                )
                if r.returncode == 0:
                    return "rpm"
            except Exception:
                pass

    if shutil.which("dpkg") and shutil.which("apt-get"):
        return "deb"
    if shutil.which("dnf") or shutil.which("zypper") or shutil.which("rpm"):
        return "rpm"
    return "tar.gz"


def compute_file_sha256(file_path):
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def parse_sha256sums_text(text, asset_name):
    """SHA256SUMS.txt içinden hedef dosya adına ait 64 karakterlik hex özeti bulur."""
    target = os.path.basename(str(asset_name or "")).strip()
    if not target or not text:
        return None
    for raw_line in str(text).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r'^([0-9a-fA-F]{64})\s+\*?(.+)$', line)
        if m:
            digest = m.group(1).lower()
            fname = os.path.basename(m.group(2).strip())
            if fname == target:
                return digest
    return None


class UpdateCheckWorker(QThread):
    check_finished = pyqtSignal(dict)

    def run(self):
        current_ver = get_current_version()
        pkg_fmt = detect_preferred_package_format()
        result = {
            "ok": False,
            "has_update": False,
            "current_version": current_ver,
            "latest_version": current_ver,
            "release_url": RELEASES_PAGE_URL,
            "release_notes": "",
            "asset_name": "",
            "asset_url": "",
            "checksum_url": "",
            "pkg_format": pkg_fmt,
            "error": ""
        }

        try:
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Linux-AI-Builder/{current_ver}"
            }
            resp = requests.get(LATEST_RELEASE_API, headers=headers, timeout=8)
            if resp.status_code != 200:
                result["error"] = f"HTTP {resp.status_code}"
                self.check_finished.emit(result)
                return

            data = resp.json()
            tag = str(data.get("tag_name") or "").strip()
            latest_ver = tag.lstrip("vV") or current_ver

            result["ok"] = True
            result["latest_version"] = latest_ver
            result["release_url"] = data.get("html_url") or RELEASES_PAGE_URL
            result["release_notes"] = (data.get("body") or "").strip()
            result["has_update"] = parse_version(latest_ver) > parse_version(current_ver)

            assets = data.get("assets") or []
            for asset in assets:
                aname = str(asset.get("name") or "").lower()
                aurl = str(asset.get("browser_download_url") or "")
                if aname in ("sha256sums.txt", "sha256sums") and aurl:
                    result["checksum_url"] = aurl
                    break

            preferred_exts = {
                "deb": (".deb", ".tar.gz"),
                "rpm": (".rpm", ".tar.gz"),
                "tar.gz": (".tar.gz", ".deb", ".rpm")
            }.get(pkg_fmt, (".tar.gz",))

            for ext in preferred_exts:
                for asset in assets:
                    name = str(asset.get("name") or "")
                    dl_url = str(asset.get("browser_download_url") or "")
                    if name.lower().endswith(ext) and dl_url:
                        result["asset_name"] = name
                        result["asset_url"] = dl_url
                        result["pkg_format"] = "deb" if ext == ".deb" else ("rpm" if ext == ".rpm" else "tar.gz")
                        break
                if result["asset_url"]:
                    break

        except Exception as e:
            result["error"] = str(e)

        self.check_finished.emit(result)


class UpdateInstallWorker(QThread):
    progress_changed = pyqtSignal(int)
    status_changed = pyqtSignal(str)
    install_finished = pyqtSignal(bool, str, str)  # success, status_code, detail

    def __init__(self, asset_url, asset_name, pkg_format, checksum_url=""):
        super().__init__()
        self.asset_url = asset_url
        self.asset_name = os.path.basename(str(asset_name or ""))
        self.pkg_format = pkg_format
        self.checksum_url = checksum_url or ""

    def run(self):
        try:
            # Çok kullanıcılı sistemlerde /tmp TOCTOU yarışını önlemek için kullanıcıya özel 0700 dizini kullan
            dl_dir = os.path.expanduser("~/.cache/linux-ai-builder/updates")
            os.makedirs(dl_dir, mode=0o700, exist_ok=True)
            try:
                os.chmod(dl_dir, 0o700)
            except OSError:
                pass
            target_path = os.path.join(dl_dir, self.asset_name)

            headers = {"User-Agent": f"Linux-AI-Builder/{get_current_version()}"}
            with requests.get(self.asset_url, headers=headers, stream=True, timeout=(10, 300)) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length", 0))
                downloaded = 0
                with open(target_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        if chunk:
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = min(99, int((downloaded / total) * 100))
                                self.progress_changed.emit(pct)

            os.chmod(target_path, 0o600)
            self.progress_changed.emit(100)

            requires_checksum = bool(self.checksum_url) or self.pkg_format in ("deb", "rpm")
            if requires_checksum:
                if not self.checksum_url:
                    try:
                        os.remove(target_path)
                    except OSError:
                        pass
                    self.install_finished.emit(
                        False, "checksum_mismatch", "SHA256SUMS.txt asset missing from release."
                    )
                    return

                self.status_changed.emit("verifying")
                cs_resp = requests.get(self.checksum_url, headers=headers, timeout=10)
                cs_resp.raise_for_status()
                expected_sha = parse_sha256sums_text(cs_resp.text, self.asset_name)
                if not expected_sha:
                    try:
                        os.remove(target_path)
                    except OSError:
                        pass
                    self.install_finished.emit(
                        False, "checksum_mismatch", f"No SHA256 entry found for {self.asset_name}."
                    )
                    return

                actual_sha = compute_file_sha256(target_path)
                if actual_sha != expected_sha:
                    try:
                        os.remove(target_path)
                    except OSError:
                        pass
                    self.install_finished.emit(
                        False,
                        "checksum_mismatch",
                        f"SHA256 mismatch (expected {expected_sha[:12]}..., got {actual_sha[:12]}...)"
                    )
                    return

            # pkexec ile sistem paket yöneticisinin okuyabilmesi için paket doğrulandıktan sonra 0644 yap
            if self.pkg_format in ("deb", "rpm"):
                try:
                    os.chmod(target_path, 0o644)
                except OSError:
                    pass

            if self.pkg_format == "deb" and shutil.which("pkexec") and shutil.which("apt-get"):
                self.status_changed.emit("installing")
                res = subprocess.run(
                    ["pkexec", "apt-get", "install", "-y", target_path],
                    capture_output=True, text=True, env=clean_subprocess_env()
                )
                if res.returncode == 0:
                    self.install_finished.emit(True, "installed", target_path)
                elif res.returncode in (126, 127):
                    self.install_finished.emit(False, "cancelled", target_path)
                else:
                    err = (res.stderr or res.stdout or "").strip()[-240:]
                    self.install_finished.emit(False, "error", err or f"Exit {res.returncode}")
                return

            if self.pkg_format == "rpm" and shutil.which("pkexec"):
                self.status_changed.emit("installing")
                if shutil.which("dnf"):
                    cmd = ["pkexec", "dnf", "install", "-y", target_path]
                elif shutil.which("zypper"):
                    cmd = ["pkexec", "zypper", "--non-interactive", "install", "--allow-unsigned-rpm", target_path]
                else:
                    cmd = ["pkexec", "rpm", "-Uvh", target_path]
                res = subprocess.run(cmd, capture_output=True, text=True, env=clean_subprocess_env())
                if res.returncode == 0:
                    self.install_finished.emit(True, "installed", target_path)
                elif res.returncode in (126, 127):
                    self.install_finished.emit(False, "cancelled", target_path)
                else:
                    err = (res.stderr or res.stdout or "").strip()[-240:]
                    self.install_finished.emit(False, "error", err or f"Exit {res.returncode}")
                return

            # .tar.gz veya pkexec olmayan sistemlerde dosyayı indirilmiş olarak bildir
            self.install_finished.emit(True, "downloaded", target_path)

        except Exception as e:
            self.install_finished.emit(False, "error", str(e))

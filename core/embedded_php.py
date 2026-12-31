import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from core.env_utils import clean_subprocess_env


STATIC_PHP_INDEX_URLS = (
    "https://dl.static-php.dev/static-php-cli/common/",
    "https://dl.static-php.dev/static-php-cli/bulk/",
)

USER_CACHE_BIN_DIR = os.path.expanduser("~/.cache/linux-ai-builder/runtime_bin")


def _app_base_dirs():
    dirs = []
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            dirs.append(os.path.abspath(sys._MEIPASS))
        dirs.append(os.path.dirname(os.path.abspath(sys.executable)))
    else:
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        dirs.append(repo_root)
    return dirs


def get_embedded_php_candidates():
    """Gömülü veya kullanıcı önbelleğindeki statik PHP ikili aday yollarını sırayla döner."""
    cands = []
    for base in _app_base_dirs():
        cands.append(os.path.join(base, "runtime_bin", "php"))
        cands.append(os.path.join(base, "bin", "php"))
    cands.append(os.path.join(USER_CACHE_BIN_DIR, "php"))
    return cands


def find_php_binary(prefer_embedded=True):
    """Çalıştırılabilir PHP CLI ikilisinin yolunu döner.

    Öncelik (prefer_embedded=True):
    1. Uygulama paketine gömülü statik PHP 8.3 (pdo_sqlite, sqlite3, mbstring, xml, curl, gd, zip dahil)
    2. Kullanıcı önbelleğindeki statik PHP (~/.cache/linux-ai-builder/runtime_bin/php)
    3. Sistem PATH içindeki php
    """
    embedded = [p for p in get_embedded_php_candidates() if os.path.isfile(p) and os.access(p, os.X_OK)]
    sys_php = shutil.which("php")
    if prefer_embedded:
        if embedded:
            return embedded[0]
        return sys_php
    return sys_php or (embedded[0] if embedded else None)


def is_embedded_php_path(php_path):
    if not php_path:
        return False
    rp = os.path.realpath(php_path)
    for cand in get_embedded_php_candidates():
        if os.path.exists(cand) and os.path.realpath(cand) == rp:
            return True
    return False


_PHP_ARCHIVE_RE = re.compile(
    r'(?:^|/)php-(\d+)\.(\d+)\.(\d+)(?:-(\d+))?-cli-linux-x86_64\.tar\.gz$'
)


def _rank_php_version(maj, min_, pat, rev=0):
    # PHP 8.3 (phpBB 3.3 / WordPress / Laravel / Symfony için en geniş uyumluluk) birinci tercih
    pref = 3 if (maj == 8 and min_ == 3) else (2 if (maj == 8 and min_ == 2) else (1 if maj == 8 else 0))
    return (pref, maj, min_, pat, rev)


def _pick_latest_static_php_url(index_body, base_url):
    """StaticPHP JSON veya HTML dizin listesinden en güncel PHP 8.3 (yoksa 8.2/8.4) linux-x86_64 CLI arşiv URL'sini seçer."""
    candidates = []
    text = (index_body or "").strip()

    # 1. JSON formatı (?format=json)
    if text.startswith("[") or text.startswith("{"):
        try:
            data = json.loads(text)
            if isinstance(data, list):
                for entry in data:
                    if not isinstance(entry, dict) or entry.get("is_dir"):
                        continue
                    rel = entry.get("full_path") or entry.get("name") or ""
                    m = _PHP_ARCHIVE_RE.search(rel)
                    if m:
                        maj, min_, pat, rev = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)
                        candidates.append((_rank_php_version(maj, min_, pat, rev), rel))
        except Exception:
            pass

    # 2. HTML dizin listesi (hem göreli hem /static-php-cli/... tam yol href'leri)
    if not candidates:
        for href in re.findall(r'href=["\']([^"\']+?\.tar\.gz)["\']', text):
            m = _PHP_ARCHIVE_RE.search(href)
            if m:
                maj, min_, pat, rev = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4) or 0)
                candidates.append((_rank_php_version(maj, min_, pat, rev), href))

    if not candidates:
        return None

    best_href = max(candidates, key=lambda x: x[0])[1]
    return urllib.parse.urljoin(base_url, best_href)


def download_embedded_php(dest_dir=None, timeout=90):
    """Resmi StaticPHP (static-php-cli) sunucusundan sıfır bağımlılıklı statik Linux x86_64 PHP CLI ikilisini indirir.

    İndirilen ikili SQLite3, PDO_SQLite, PDO_MySQL, PDO_PgSQL, mbstring, xml, curl, gd, zip, openssl uzantılarını içerir.
    Dönüş: (php_binary_path, version_line)
    """
    target_dir = os.path.abspath(dest_dir or USER_CACHE_BIN_DIR)
    os.makedirs(target_dir, mode=0o755, exist_ok=True)
    headers = {"User-Agent": "LinuxAIBuilder/1.0 (+https://github.com/Bayborahan/Linux-AI-Builder)"}

    tar_url = None
    last_err = ""
    for idx_url in STATIC_PHP_INDEX_URLS:
        for probe_url in (idx_url.rstrip("/") + "/?format=json", idx_url):
            try:
                req = urllib.request.Request(probe_url, headers=headers)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                tar_url = _pick_latest_static_php_url(body, idx_url)
                if tar_url:
                    break
            except Exception as e:
                last_err = str(e)
        if tar_url:
            break

    if not tar_url:
        raise RuntimeError(f"Static PHP indirme bağlantısı bulunamadı: {last_err or 'dizin boş'}")

    with tempfile.TemporaryDirectory(prefix="lab_php_dl_") as tmp_dir:
        tar_path = os.path.join(tmp_dir, "php-static.tar.gz")
        req = urllib.request.Request(tar_url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tar_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f, length=65536)

        extracted_php = None
        with tarfile.open(tar_path, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile() and os.path.basename(member.name) == "php":
                    src = tf.extractfile(member)
                    if src is None:
                        continue
                    extracted_php = os.path.join(tmp_dir, "php")
                    with src, open(extracted_php, "wb") as dst:
                        shutil.copyfileobj(src, dst, length=65536)
                    break

        if not extracted_php or not os.path.isfile(extracted_php):
            raise RuntimeError("İndirilen arşiv içinde 'php' ikilisi bulunamadı.")

        os.chmod(extracted_php, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        final_php = os.path.join(target_dir, "php")
        tmp_final = final_php + ".new"
        shutil.copy2(extracted_php, tmp_final)
        os.chmod(tmp_final, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
        os.replace(tmp_final, final_php)

    ver_line = ""
    try:
        res = subprocess.run([final_php, "-v"], capture_output=True, text=True, timeout=6, env=clean_subprocess_env())
        if res.returncode == 0 and res.stdout.strip():
            ver_line = res.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return final_php, ver_line

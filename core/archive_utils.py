import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from core.env_utils import clean_subprocess_env


ARCHIVE_EXTENSIONS = (
    ".tar.gz",
    ".tar.bz2",
    ".tar.xz",
    ".tgz",
    ".tbz2",
    ".txz",
    ".tar",
    ".zip",
    ".rar",
    ".7z",
)

ARCHIVE_DIALOG_FILTER = (
    "Archives (*.zip *.tar *.tar.gz *.tgz *.tar.bz2 *.tbz2 *.tar.xz *.txz *.rar *.7z);;"
    "ZIP (*.zip);;TAR (*.tar *.tar.gz *.tgz *.tar.bz2 *.tar.xz);;RAR (*.rar);;7-Zip (*.7z);;All Files (*)"
)

_MAX_EXTRACT_FILES = 20000
_MAX_EXTRACT_BYTES = 512 * 1024 * 1024  # 512 MB safety cap


def is_archive_file(path):
    """Verilen dosya yolunun desteklenen bir sıkıştırılmış arşiv olup olmadığını döner."""
    if not path:
        return False
    low = str(path).strip().lower()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTENSIONS)


def strip_archive_extension(filename):
    """'my-app.tar.gz' -> 'my-app', 'game.zip' -> 'game'."""
    base = os.path.basename(str(filename or "")).strip()
    low = base.lower()
    for ext in ARCHIVE_EXTENSIONS:
        if low.endswith(ext):
            stem = base[:-len(ext)]
            return stem or "archive-project"
    return os.path.splitext(base)[0] or "archive-project"


def _sanitize_folder_slug(name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(name or "").strip()).strip("-._")
    return cleaned[:64] or "imported-project"


def _is_within_dir(base_real, target_path):
    target_real = os.path.realpath(target_path)
    try:
        return os.path.commonpath([base_real, target_real]) == base_real
    except ValueError:
        return False


def _validate_member_relpath(raw_name):
    """Zip-Slip / path traversal koruması: geçersiz veya tehlikeli yollar için None döner."""
    if not raw_name:
        return None
    norm = raw_name.replace("\\", "/")
    if norm.startswith("/") or re.match(r"^[A-Za-z]:", norm):
        return None
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if parts[0] == "__MACOSX":
        return None
    return os.path.join(*parts)


def _extract_zip_safe(archive_path, dest_dir):
    dest_real = os.path.realpath(dest_dir)
    extracted_files = 0
    total_bytes = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            # Unix symlink girişlerini atla (symlink kaçış koruması)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                continue
            rel = _validate_member_relpath(info.filename)
            if not rel:
                continue
            target = os.path.join(dest_real, rel)
            if not _is_within_dir(dest_real, target):
                continue
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            extracted_files += 1
            if extracted_files > _MAX_EXTRACT_FILES:
                raise RuntimeError("Arşiv çok fazla dosya içeriyor (güvenlik sınırı aşıldı).")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > _MAX_EXTRACT_BYTES:
                        raise RuntimeError("Arşiv boyutu güvenlik sınırını (512 MB) aşıyor.")
                    dst.write(chunk)


def _extract_tar_safe(archive_path, dest_dir):
    dest_real = os.path.realpath(dest_dir)
    extracted_files = 0
    total_bytes = 0
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
            # Yalnızca düzenli dosya ve klasörlere izin ver (symlink, hardlink, device engellenir)
            if not (member.isfile() or member.isdir()):
                continue
            rel = _validate_member_relpath(member.name)
            if not rel:
                continue
            target = os.path.join(dest_real, rel)
            if not _is_within_dir(dest_real, target):
                continue
            if member.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            extracted_files += 1
            if extracted_files > _MAX_EXTRACT_FILES:
                raise RuntimeError("Arşiv çok fazla dosya içeriyor (güvenlik sınırı aşıldı).")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = tf.extractfile(member)
            if src is None:
                continue
            with src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > _MAX_EXTRACT_BYTES:
                        raise RuntimeError("Arşiv boyutu güvenlik sınırını (512 MB) aşıyor.")
                    dst.write(chunk)


def _copy_safe_tree(src_root, dst_root):
    src_real = os.path.realpath(src_root)
    dst_real = os.path.realpath(dst_root)
    count = 0
    total_bytes = 0
    for root, dirs, files in os.walk(src_real, followlinks=False):
        dirs[:] = [d for d in dirs if d != "__MACOSX" and not os.path.islink(os.path.join(root, d))]
        rel_root = os.path.relpath(root, src_real)
        out_dir = dst_real if rel_root == "." else os.path.join(dst_real, rel_root)
        if not _is_within_dir(dst_real, out_dir):
            continue
        os.makedirs(out_dir, exist_ok=True)
        for f in files:
            src_f = os.path.join(root, f)
            if os.path.islink(src_f) or not os.path.isfile(src_f):
                continue
            count += 1
            if count > _MAX_EXTRACT_FILES:
                raise RuntimeError("Arşiv çok fazla dosya içeriyor (güvenlik sınırı aşıldı).")
            sz = os.path.getsize(src_f)
            total_bytes += sz
            if total_bytes > _MAX_EXTRACT_BYTES:
                raise RuntimeError("Arşiv boyutu güvenlik sınırını (512 MB) aşıyor.")
            dst_f = os.path.join(out_dir, f)
            if _is_within_dir(dst_real, dst_f):
                shutil.copy2(src_f, dst_f)


def _extract_external_archive(archive_path, dest_dir, kind):
    """RAR ve 7z arşivlerini sistem araçlarıyla (unrar/unar/7z/bsdtar) izole geçici klasöre açıp güvenle kopyalar."""
    env = clean_subprocess_env()
    with tempfile.TemporaryDirectory(prefix="lab_arc_") as stage_dir:
        cmds = []
        if kind == "rar":
            if shutil.which("unrar"):
                cmds.append(["unrar", "x", "-o+", "-idq", archive_path, stage_dir + os.sep])
            if shutil.which("unar"):
                cmds.append(["unar", "-q", "-f", "-o", stage_dir, archive_path])
            if shutil.which("7z"):
                cmds.append(["7z", "x", "-y", f"-o{stage_dir}", archive_path])
            if shutil.which("bsdtar"):
                cmds.append(["bsdtar", "-xf", archive_path, "-C", stage_dir])
        elif kind == "7z":
            for b in ("7z", "7za", "7zr"):
                if shutil.which(b):
                    cmds.append([b, "x", "-y", f"-o{stage_dir}", archive_path])
                    break
            if shutil.which("unar"):
                cmds.append(["unar", "-q", "-f", "-o", stage_dir, archive_path])
            if shutil.which("bsdtar"):
                cmds.append(["bsdtar", "-xf", archive_path, "-C", stage_dir])

        if not cmds:
            hint = "unrar / unar / p7zip-full" if kind == "rar" else "p7zip-full / 7z"
            raise RuntimeError(
                f".{kind} arşivini açmak için sistemde uygun araç bulunamadı. Kurmak için: sudo apt install {hint}"
            )

        last_err = ""
        extracted_ok = False
        for argv in cmds:
            try:
                res = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=env)
                if res.returncode == 0:
                    extracted_ok = True
                    break
                last_err = (res.stderr or res.stdout or "").strip()[:300]
            except Exception as e:
                last_err = str(e)

        if not extracted_ok:
            raise RuntimeError(f".{kind} arşivi açılamadı: {last_err or 'bilinmeyen hata'}")

        _copy_safe_tree(stage_dir, dest_dir)


def _flatten_single_root_folder(dest_dir):
    """Arşiv içinde tek bir kök klasör varsa (örn. my-proj/index.html) gereksiz iç içe klasörü düzleştirir."""
    try:
        entries = [e for e in os.listdir(dest_dir) if e != "__MACOSX"]
    except OSError:
        return
    if len(entries) != 1:
        return
    only_child = os.path.join(dest_dir, entries[0])
    if not os.path.isdir(only_child) or os.path.islink(only_child):
        return
    # Alt klasörün kendisiyle aynı adlı bir alt öğesi varsa çakışmaması için geçici ada taşı
    tmp_holder = os.path.join(dest_dir, f".__lab_flatten_{os.getpid()}")
    os.rename(only_child, tmp_holder)
    try:
        for item in os.listdir(tmp_holder):
            shutil.move(os.path.join(tmp_holder, item), os.path.join(dest_dir, item))
    finally:
        shutil.rmtree(tmp_holder, ignore_errors=True)


def extract_archive_into_dir(archive_path, dest_dir, flatten_single_root=False):
    """Verilen arşivi (zip/tar/tar.gz/tgz/tar.bz2/tar.xz/rar/7z) güvenle dest_dir içine çıkarır."""
    if not archive_path or not os.path.isfile(archive_path):
        raise FileNotFoundError(f"Arşiv dosyası bulunamadı: {archive_path}")

    low = archive_path.lower()
    os.makedirs(dest_dir, exist_ok=True)

    if low.endswith(".zip"):
        _extract_zip_safe(archive_path, dest_dir)
    elif low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        _extract_tar_safe(archive_path, dest_dir)
    elif low.endswith(".rar"):
        _extract_external_archive(archive_path, dest_dir, "rar")
    elif low.endswith(".7z"):
        _extract_external_archive(archive_path, dest_dir, "7z")
    else:
        raise ValueError(f"Desteklenmeyen arşiv biçimi: {os.path.basename(archive_path)}")

    if flatten_single_root:
        _flatten_single_root_folder(dest_dir)
    return os.path.abspath(dest_dir)


def extract_archive_as_project(archive_path, base_workspace_dir):
    """Arşivi çalışma alanı altında temiz ve çakışmasız bir proje klasörüne çıkarır ve yolunu döner."""
    base_dir = os.path.abspath(os.path.expanduser(base_workspace_dir or "~/Documents/AI-Projects"))
    os.makedirs(base_dir, exist_ok=True)

    slug = _sanitize_folder_slug(strip_archive_extension(archive_path))
    target_dir = os.path.join(base_dir, slug)
    counter = 2
    while os.path.exists(target_dir) and os.listdir(target_dir):
        target_dir = os.path.join(base_dir, f"{slug}-{counter}")
        counter += 1

    os.makedirs(target_dir, exist_ok=True)
    try:
        extract_archive_into_dir(archive_path, target_dir, flatten_single_root=True)
    except Exception:
        shutil.rmtree(target_dir, ignore_errors=True)
        raise
    return os.path.abspath(target_dir)

import io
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

EXPORT_ARCHIVE_FILTER = (
    "ZIP Archive (*.zip);;"
    "TAR.GZ Archive (*.tar.gz);;"
    "TAR.XZ Archive (*.tar.xz);;"
    "TAR.BZ2 Archive (*.tar.bz2);;"
    "7-Zip Archive (*.7z);;"
    "TAR Archive (*.tar)"
)

ARCHIVE_DIALOG_FILTER = (
    "Archives (*.zip *.tar *.tar.gz *.tgz *.tar.bz2 *.tbz2 *.tar.xz *.txz *.rar *.7z *.bin);;"
    "ZIP (*.zip);;TAR (*.tar *.tar.gz *.tgz *.tar.bz2 *.tar.xz);;RAR (*.rar);;7-Zip (*.7z);;Binary (*.bin);;All Files (*)"
)

_SKIP_EXPORT_DIRS = frozenset({
    "venv", ".venv", "env", ".git", "__pycache__", "node_modules", ".snapshots", "target", "dist", "build"
})

_MAX_EXTRACT_FILES = 20000
_MAX_EXTRACT_BYTES = 512 * 1024 * 1024  # 512 MB safety cap


def is_archive_file(path):
    """Verilen dosya yolunun desteklenen bir sıkıştırılmış arşiv olup olmadığını döner."""
    if not path:
        return False
    low = str(path).strip().lower()
    return any(low.endswith(ext) for ext in ARCHIVE_EXTENSIONS)


def is_binary_container_file(path):
    if not path:
        return False
    return str(path).strip().lower().endswith(".bin")


def strip_archive_extension(filename):
    """'my-app.tar.gz' -> 'my-app', 'game.zip' -> 'game', 'fw.bin' -> 'fw'."""
    base = os.path.basename(str(filename or "")).strip()
    low = base.lower()
    for ext in ARCHIVE_EXTENSIONS + (".bin",):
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


def detect_embedded_archive_in_bin(bin_path, max_scan_bytes=2 * 1024 * 1024):
    """Bir .bin dosyası içinde gömülü arşiv imzası (ZIP, GZIP, XZ, BZIP2, 7z) arar.

    Dönüş: (kind, offset) veya (None, -1).
    """
    if not bin_path or not os.path.isfile(bin_path):
        return None, -1
    try:
        with open(bin_path, "rb") as f:
            head = f.read(max_scan_bytes)
    except OSError:
        return None, -1

    # Önce dosyanın başındaki kesin imzaları kontrol et
    if head.startswith(b"PK\x03\x04"):
        return "zip", 0
    if head.startswith(b"\x37\x7a\xbc\xaf\x27\x1c"):
        return "7z", 0
    if head.startswith(b"\x1f\x8b\x08"):
        return "tar.gz", 0
    if head.startswith(b"\xfd7zXZ\x00"):
        return "tar.xz", 0
    if head.startswith(b"BZh"):
        return "tar.bz2", 0
    if len(head) > 265 and head[257:262] == b"ustar":
        return "tar", 0

    # Self-extracting (.bin / .run shell script + payload) kontrolü
    if head.startswith(b"#!"):
        for sig, kind in (
            (b"PK\x03\x04", "zip"),
            (b"\x1f\x8b\x08", "tar.gz"),
            (b"\xfd7zXZ\x00", "tar.xz"),
            (b"\x37\x7a\xbc\xaf\x27\x1c", "7z"),
        ):
            pos = head.find(sig, 16)
            if pos != -1:
                return kind, pos
    return None, -1


def inspect_binary_file(bin_path):
    """Derlenmiş ELF / firmware / ham .bin dosyası için okunabilir teknik özet + Hex dökümü üretir."""
    size = os.path.getsize(bin_path)
    with open(bin_path, "rb") as f:
        sample = f.read(4096)

    kind = "Raw Binary / Firmware Data"
    arch = ""
    if sample.startswith(b"\x7fELF"):
        bits = "64-bit" if len(sample) > 4 and sample[4] == 2 else "32-bit"
        endian = "Little-Endian" if len(sample) > 5 and sample[5] == 1 else "Big-Endian"
        machine_map = {0x3E: "x86_64", 0x03: "x86", 0x28: "ARM", 0xB7: "AArch64", 0xF3: "RISC-V"}
        e_mach = int.from_bytes(sample[18:20], "little" if endian == "Little-Endian" else "big") if len(sample) >= 20 else 0
        arch = machine_map.get(e_mach, f"machine=0x{e_mach:x}")
        kind = f"Linux ELF Binary ({bits}, {endian}, {arch})"
    elif sample.startswith(b"MZ"):
        kind = "Windows PE/MZ Executable"
    elif sample.startswith(b"\xe9") and len(sample) > 16:
        kind = "ESP8266/ESP32 Firmware Image (magic 0xE9)"
    elif sample.startswith(b"#!"):
        kind = "Self-Extracting Script / Installer"
    elif len(sample) > 32774 and sample[32769:32774] == b"CD001":
        kind = "ISO-9660 Disc Image"

    # İlk 256 baytın Hex + ASCII dökümü
    hex_lines = []
    preview_bytes = sample[:256]
    for off in range(0, len(preview_bytes), 16):
        chunk = preview_bytes[off:off + 16]
        hex_part = " ".join(f"{b:02x}" for b in chunk).ljust(47)
        asc_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        hex_lines.append(f"{off:08x}  {hex_part}  |{asc_part}|")

    # Okunabilir ASCII stringler (en az 5 karakter)
    ascii_strings = [m.decode("ascii", errors="ignore") for m in re.findall(rb"[ -~]{5,60}", sample)][:18]

    emb_kind, emb_off = detect_embedded_archive_in_bin(bin_path)
    return {
        "path": bin_path,
        "name": os.path.basename(bin_path),
        "size_bytes": size,
        "kind": kind,
        "embedded_archive": emb_kind,
        "embedded_offset": emb_off,
        "hex_dump": "\n".join(hex_lines),
        "strings": ascii_strings,
    }


def _extract_zip_safe(archive_path, dest_dir):
    dest_real = os.path.realpath(dest_dir)
    extracted_files = 0
    total_bytes = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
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
                raise RuntimeError("Archive exceeds safety file limit (20,000 files).")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > _MAX_EXTRACT_BYTES:
                        raise RuntimeError("Archive exceeds safety size limit (512 MB).")
                    dst.write(chunk)


def _extract_tar_safe(archive_path, dest_dir):
    dest_real = os.path.realpath(dest_dir)
    extracted_files = 0
    total_bytes = 0
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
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
                raise RuntimeError("Archive exceeds safety file limit (20,000 files).")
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
                        raise RuntimeError("Archive exceeds safety size limit (512 MB).")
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
                raise RuntimeError("Archive exceeds safety file limit (20,000 files).")
            sz = os.path.getsize(src_f)
            total_bytes += sz
            if total_bytes > _MAX_EXTRACT_BYTES:
                raise RuntimeError("Archive exceeds safety size limit (512 MB).")
            dst_f = os.path.join(out_dir, f)
            if _is_within_dir(dst_real, dst_f):
                shutil.copy2(src_f, dst_f)


def _extract_7z_safe(archive_path, dest_dir):
    """Önce gömülü py7zr ile (sıfır dış bağımlılık), yoksa sistem 7z/unar/bsdtar ile güvenli çıkarır."""
    try:
        import py7zr
        with tempfile.TemporaryDirectory(prefix="lab_7z_") as stage_dir:
            with py7zr.SevenZipFile(archive_path, mode="r") as z7:
                safe_names = [n for n in z7.getnames() if _validate_member_relpath(n)]
                if len(safe_names) > _MAX_EXTRACT_FILES:
                    raise RuntimeError("Archive exceeds safety file limit (20,000 files).")
                if safe_names:
                    z7.extract(path=stage_dir, targets=safe_names)
            _copy_safe_tree(stage_dir, dest_dir)
        return
    except ImportError:
        pass
    _extract_external_archive(archive_path, dest_dir, "7z")


def _extract_external_archive(archive_path, dest_dir, kind):
    """RAR ve yedek 7z arşivlerini sistem araçlarıyla (unrar/unar/7z/bsdtar) izole geçici klasöre açıp güvenle kopyalar."""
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
            hint = "unar p7zip-full (or unrar)" if kind == "rar" else "p7zip-full"
            raise RuntimeError(
                f"No extractor found for .{kind} archives. Install: sudo apt install {hint}"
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
            raise RuntimeError(f"Failed to extract .{kind} archive: {last_err or 'unknown error'}")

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
    tmp_holder = os.path.join(dest_dir, f".__lab_flatten_{os.getpid()}")
    os.rename(only_child, tmp_holder)
    try:
        for item in os.listdir(tmp_holder):
            shutil.move(os.path.join(tmp_holder, item), os.path.join(dest_dir, item))
    finally:
        shutil.rmtree(tmp_holder, ignore_errors=True)


def extract_archive_into_dir(archive_path, dest_dir, flatten_single_root=False):
    """Verilen arşivi (zip/tar/tar.gz/tgz/tar.bz2/tar.xz/rar/7z veya gömülü arşivli .bin) güvenle dest_dir içine çıkarır."""
    if not archive_path or not os.path.isfile(archive_path):
        raise FileNotFoundError(f"Archive file not found: {archive_path}")

    low = archive_path.lower()
    os.makedirs(dest_dir, exist_ok=True)

    if low.endswith(".bin"):
        emb_kind, emb_off = detect_embedded_archive_in_bin(archive_path)
        if not emb_kind:
            raise ValueError(f"'{os.path.basename(archive_path)}' does not contain an embedded project archive.")
        with tempfile.TemporaryDirectory(prefix="lab_bin_") as tmp_dir:
            payload_file = os.path.join(tmp_dir, f"payload.{emb_kind}")
            with open(archive_path, "rb") as src, open(payload_file, "wb") as dst:
                src.seek(emb_off)
                shutil.copyfileobj(src, dst, length=65536)
            return extract_archive_into_dir(payload_file, dest_dir, flatten_single_root=flatten_single_root)

    if low.endswith(".zip"):
        _extract_zip_safe(archive_path, dest_dir)
    elif low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        _extract_tar_safe(archive_path, dest_dir)
    elif low.endswith(".7z"):
        _extract_7z_safe(archive_path, dest_dir)
    elif low.endswith(".rar"):
        _extract_external_archive(archive_path, dest_dir, "rar")
    else:
        raise ValueError(f"Unsupported archive format: {os.path.basename(archive_path)}")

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


def _infer_export_format(output_path, explicit_format="auto"):
    fmt = str(explicit_format or "auto").strip().lower().lstrip(".")
    if fmt and fmt != "auto":
        if fmt == "tgz":
            return "tar.gz"
        if fmt == "tbz2":
            return "tar.bz2"
        if fmt == "txz":
            return "tar.xz"
        return fmt

    low = str(output_path or "").lower()
    for ext, norm in (
        (".tar.gz", "tar.gz"), (".tgz", "tar.gz"),
        (".tar.bz2", "tar.bz2"), (".tbz2", "tar.bz2"),
        (".tar.xz", "tar.xz"), (".txz", "tar.xz"),
        (".tar", "tar"), (".7z", "7z"), (".zip", "zip"),
    ):
        if low.endswith(ext):
            return norm
    return "zip"


def create_archive_from_paths(output_path, root_dir, rel_sources=None, archive_format="auto"):
    """Klasör veya seçili dosyaları zip/tar/tar.gz/tar.bz2/tar.xz/7z biçiminde paketler.

    Dönüş: (abs_output_path, file_count, size_bytes)
    """
    root_real = os.path.realpath(root_dir)
    out_abs = os.path.abspath(output_path)
    out_real = os.path.realpath(out_abs)
    os.makedirs(os.path.dirname(out_abs), exist_ok=True)

    fmt = _infer_export_format(out_abs, archive_format)
    if fmt not in ("zip", "tar", "tar.gz", "tar.bz2", "tar.xz", "7z"):
        raise ValueError(f"Unsupported compression format '{fmt}'. Supported: zip, tar, tar.gz, tar.bz2, tar.xz, 7z")

    # Paketlenecek (full_path, arcname) çiftlerini topla
    entries = []
    seen = set()

    def _collect(abs_p):
        real_p = os.path.realpath(abs_p)
        if not _is_within_dir(root_real, real_p) or real_p == out_real:
            return
        if os.path.isfile(real_p):
            arc = os.path.relpath(real_p, root_real).replace("\\", "/")
            if arc not in seen:
                seen.add(arc)
                entries.append((real_p, arc))
        elif os.path.isdir(real_p):
            for r, dirs, files in os.walk(real_p):
                dirs[:] = sorted(d for d in dirs if d not in _SKIP_EXPORT_DIRS)
                for f in sorted(files):
                    fp = os.path.join(r, f)
                    rfp = os.path.realpath(fp)
                    if rfp == out_real or not os.path.isfile(rfp):
                        continue
                    arc = os.path.relpath(rfp, root_real).replace("\\", "/")
                    if arc not in seen:
                        seen.add(arc)
                        entries.append((rfp, arc))

    if rel_sources:
        for s in rel_sources:
            clean_s = str(s or "").strip().lstrip("/")
            if not clean_s or clean_s == ".":
                _collect(root_real)
            else:
                _collect(os.path.join(root_real, clean_s))
    else:
        _collect(root_real)

    if not entries:
        raise RuntimeError("No files found to compress.")

    if fmt == "zip":
        with zipfile.ZipFile(out_abs, "w", zipfile.ZIP_DEFLATED) as zf:
            for fp, arc in entries:
                zf.write(fp, arc)
    elif fmt in ("tar", "tar.gz", "tar.bz2", "tar.xz"):
        mode_map = {"tar": "w", "tar.gz": "w:gz", "tar.bz2": "w:bz2", "tar.xz": "w:xz"}
        with tarfile.open(out_abs, mode_map[fmt]) as tf:
            for fp, arc in entries:
                tf.add(fp, arcname=arc)
    elif fmt == "7z":
        used_py7zr = False
        try:
            import py7zr
            with py7zr.SevenZipFile(out_abs, "w") as z7:
                for fp, arc in entries:
                    z7.write(fp, arcname=arc)
            used_py7zr = True
        except ImportError:
            pass
        if not used_py7zr:
            bin_7z = shutil.which("7z") or shutil.which("7za") or shutil.which("7zr")
            if not bin_7z:
                raise RuntimeError("Creating .7z requires py7zr or p7zip-full (`pip install py7zr` or `sudo apt install p7zip-full`).")
            if os.path.exists(out_abs):
                os.remove(out_abs)
            argv = [bin_7z, "a", "-y", out_abs] + [arc for _, arc in entries]
            res = subprocess.run(argv, cwd=root_real, capture_output=True, text=True, timeout=60, env=clean_subprocess_env())
            if res.returncode != 0:
                raise RuntimeError((res.stderr or res.stdout or "7z compression failed").strip()[:300])

    return out_abs, len(entries), os.path.getsize(out_abs)

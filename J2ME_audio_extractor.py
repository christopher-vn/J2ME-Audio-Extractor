#!/usr/bin/env python3
"""
J2ME Audio Extractor
====================
Universal audio extractor for J2ME mobile games.

Automatically detects the packaging format and extracts audio.

Supported formats:
  - Bare audio files without extension (MIDI, WAV, AMR)
  - Overtaker 3D        — packed ca.java format
  - Gameloft LZMA       — ResInfo.bin + LZMA pack (Motocross Trial Extreme etc.)
  - Gameloft IGP        — numbered packs with MIME prefix (Iron Man 2 etc.)
  - Blind scan          — magic bytes search in any container

Usage:
  python j2me_audio_extractor.py scan <source> <output_dir> [options]

  <source> — JAR file, ZIP archive, directory or single file.

  Options:
    --map <resmap.txt>   Rename map file for extracted audio.
                         Line format: filename:block_index=new_name.ext
                         Example: df67_0:0=chernobyl.mid
    --min-mp3 <bytes>    Minimum MP3 block size with --mp3 (default: 4096).
    --mp3                Enable MP3 search (disabled by default — prone to false positives).
    --skip-ext <ext>     Skip files with given extension (repeatable).
                         Example: --skip-ext bin --skip-ext class

  Examples:
    python j2me_audio_extractor.py scan game.jar ./out/
    python j2me_audio_extractor.py scan unpacked_dir/ ./out/
    python j2me_audio_extractor.py scan game.jar ./out/ --mp3 --min-mp3 8192
    python j2me_audio_extractor.py scan game.jar ./out/ --map names.txt

Additional commands:
  genmap <scan_output_dir> <mapfile.txt>
      Generate a rename map template from scan results.
      Example: python j2me_audio_extractor.py genmap ./out/ names.txt

  info <file_or_jar>
      Show file info: format, resource count.
"""

import sys
import os
import re
import struct
import lzma
import zipfile


# ══════════════════════════════════════════════════════════════════════════════
# CONSTANTS AND FORMAT DETECTION
# ══════════════════════════════════════════════════════════════════════════════

AUDIO_MAGIC = [
    (b'MThd',      'mid', 'MIDI'),
    (b'RIFF',      'wav', 'WAV'),
    (b'#!AMR-WB',  'awb', 'AMR-WB'),
    (b'#!AMR',     'amr', 'AMR-NB'),
    (b'\xff\xfb',  'mp3', 'MP3'),
    (b'\xff\xf3',  'mp3', 'MP3'),
    (b'\xff\xfa',  'mp3', 'MP3'),
    (b'\xff\xe3',  'mp3', 'MP3'),
    (b'ID3',       'mp3', 'MP3(ID3)'),
]

# File extensions that never contain audio at the top level
SKIP_EXTENSIONS_DEFAULT = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.class',
                            '.MF', '.properties', '.ini', '.jad', '.java'}

# Magic bytes of containers where MP3/WAV sync words are almost always noise.
# In these files we search for MIDI ONLY (4-byte MThd — reliable detector).
NOISY_CONTAINER_MAGIC = [
    b'\xca\xfe\xba\xbe',   # Java .class
    b'\x89PNG',             # PNG
    b'GIF8',                # GIF
    b'PK\x03\x04',         # nested ZIP
]


def detect_audio(data):
    """Detect audio format by magic bytes. Returns (ext, fmt) or (None, None)."""
    for magic, ext, fmt in AUDIO_MAGIC:
        if data[:len(magic)] == magic:
            return ext, fmt
    return None, None


def _is_noisy_container(data):
    """Return True if file is a known noisy container (search MIDI only)."""
    for magic in NOISY_CONTAINER_MAGIC:
        if data[:len(magic)] == magic:
            return True
    # Silent Hill 'sh' chunks: [any][any]['s']['h']
    if len(data) >= 4 and data[2:4] == b'sh':
        return True
    return False


def _is_valid_mp3_frame(data, pos):
    """Check MP3 frame validity by first 4 bytes."""
    if pos + 4 > len(data):
        return False
    b0, b1, b2 = data[pos], data[pos + 1], data[pos + 2]
    if b0 != 0xFF or (b1 & 0xE0) != 0xE0:
        return False
    if ((b2 >> 4) & 0xF) == 0xF:   # reserved bitrate
        return False
    if ((b2 >> 2) & 0x3) == 0x3:   # reserved sample rate
        return False
    return True


def _mp3_frame_size(data, pos):
    """Calculate MP3 frame size. Return 0 if frame is invalid."""
    if not _is_valid_mp3_frame(data, pos):
        return 0
    b1, b2, b3 = data[pos + 1], data[pos + 2], data[pos + 3]

    # MPEG version
    version_id = (b1 >> 3) & 0x3
    if version_id == 1:     # reserved
        return 0
    # Layer
    layer = (b1 >> 1) & 0x3
    if layer == 0:          # reserved
        return 0
    layer = 4 - layer       # 1, 2 or 3

    # Bitrate index
    bitrate_idx = (b2 >> 4) & 0xF
    BITRATES_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
    if layer != 3 or bitrate_idx == 0 or bitrate_idx == 15:
        return 0
    bitrate = BITRATES_L3[bitrate_idx] * 1000

    # Sample rate
    sr_idx = (b2 >> 2) & 0x3
    SR_TABLE = {0b00: {0b11: 44100, 0b10: 48000, 0b00: 32000},
                0b10: {0b11: 22050, 0b10: 24000, 0b00: 16000},
                0b01: {0b11: 11025, 0b10: 12000, 0b00: 8000}}
    version_key = {0b11: 0b11, 0b10: 0b10, 0b00: 0b01}.get(version_id)
    if version_key is None or sr_idx == 3:
        return 0
    sample_rate = SR_TABLE.get(version_key, {}).get(sr_idx, 0)
    if sample_rate == 0:
        return 0

    padding = (b2 >> 1) & 0x1
    frame_size = (144 * bitrate) // sample_rate + padding
    return frame_size if frame_size > 0 else 0


def _has_consecutive_mp3_frames(data, pos, count=3):
    """Check for N consecutive valid MP3 frames starting at pos."""
    cur = pos
    for _ in range(count):
        size = _mp3_frame_size(data, cur)
        if size == 0:
            return False
        cur += size
        if cur >= len(data):
            return False
    return True


# ══════════════════════════════════════════════════════════════════════════════
# AUDIO BLOCK LENGTH CALCULATION
# ══════════════════════════════════════════════════════════════════════════════

def _midi_length(data, start):
    if data[start:start+4] != b'MThd' or start + 14 > len(data):
        return None
    header_len = struct.unpack_from('>I', data, start + 4)[0]
    # MIDI spec: MThd header length is always 6 bytes.
    # Any other value is a false positive (random bytes in .class files etc.)
    if header_len != 6:
        return None
    num_tracks = struct.unpack_from('>H', data, start + 10)[0]
    division   = struct.unpack_from('>H', data, start + 12)[0]
    # Additional sanity checks
    if num_tracks == 0 or num_tracks > 256 or division == 0:
        return None
    pos = start + 8 + header_len
    for _ in range(num_tracks):
        if pos + 8 > len(data) or data[pos:pos+4] != b'MTrk':
            break
        track_len = struct.unpack_from('>I', data, pos + 4)[0]
        if pos + 8 + track_len > len(data):
            break
        pos += 8 + track_len
    # Final length must not exceed source boundary
    if pos > len(data):
        return None
    return pos - start


def _wav_length(data, start):
    if data[start:start+4] != b'RIFF' or start + 8 > len(data):
        return None
    return 8 + struct.unpack_from('<I', data, start + 4)[0]


def _amr_length(data, start):
    for i in range(start + 10, len(data) - 4):
        for magic, _, _ in AUDIO_MAGIC:
            if data[i:i+len(magic)] == magic:
                return i - start
    return len(data) - start


def _mp3_length(data, start, min_size):
    for j in range(start + min_size, len(data) - 4):
        for m2, ext2, _ in AUDIO_MAGIC:
            if data[j:j+len(m2)] == m2:
                if ext2 == 'mp3' and not _is_valid_mp3_frame(data, j):
                    continue
                return j - start
    return len(data) - start


# ══════════════════════════════════════════════════════════════════════════════
# PACKAGING FORMAT DETECTION
# ══════════════════════════════════════════════════════════════════════════════

def _detect_overtaker(data):
    """Detect Overtaker format. Return entry count or 0."""
    try:
        for n in range(1, 64):
            off0 = struct.unpack_from('>H', data, 0)[0]
            if off0 == n * 4:
                len0 = struct.unpack_from('>H', data, 2)[0]
                if off0 + len0 <= len(data):
                    # Extra check: first entry must be audio
                    chunk = data[off0:off0+4]
                    if detect_audio(chunk)[0] is not None:
                        return n
    except Exception:
        pass
    return 0


def _detect_resinfo(data, name=''):
    """Detect ResInfo.bin (Gameloft LZMA). Return True/False."""
    # Gameloft always names the index file ResInfo.bin
    if name and 'resinfo' not in name.lower():
        return False
    if len(data) % 10 != 0:
        return False
    n = len(data) // 10
    if not (50 <= n <= 2048):
        return False
    type_counts = {}
    for i in range(n):
        t = data[i * 10]
        type_counts[t] = type_counts.get(t, 0) + 1
    if type_counts.get(21, 0) == 0:
        return False
    small_types = sum(c for t, c in type_counts.items() if t < 30)
    return small_types >= n * 0.8


def _is_igp_mime_table(data):
    """Check if file is a Gameloft IGP MIME table."""
    if len(data) < 3 or data[0] == 0 or data[0] > 16:
        return False
    pos, count = 1, data[0]
    try:
        for _ in range(count):
            slen = data[pos]; pos += 1
            s = data[pos:pos+slen].decode('ascii')
            pos += slen
            if not s.startswith('audio/'):
                return False
        return pos == len(data)
    except Exception:
        return False


def _parse_mime_table(data):
    count, pos, types = data[0], 1, []
    for _ in range(count):
        slen = data[pos]; pos += 1
        types.append(data[pos:pos+slen].decode('ascii', errors='replace'))
        pos += slen
    return types


def _parse_igp_pack(data, mime_types):
    """Parse IGP pack. Return list of (mime_str, payload) or None.

    Supports two variants:
      - Iron Man 2: mime_byte 0..N, payload always raw
      - Nitro Street Racing 2 / hybrid: mime_byte >= 127 → payload LZMA-compressed,
        real MIME index = mime_byte - 127
    """
    if len(data) < 6:
        return []
    total_res  = struct.unpack_from('<H', data, 0)[0]
    num_chunks = struct.unpack_from('<H', data, 2)[0]
    if total_res == 0 or total_res > 4096 or num_chunks == 0 or num_chunks > 64:
        return []
    hdr_size = 4 + num_chunks * 2
    if hdr_size + (total_res + 1) * 4 > len(data):
        return []
    offsets = [struct.unpack_from('<I', data, hdr_size + i*4)[0]
               for i in range(total_res + 1)]
    results = []
    for i in range(total_res):
        start, size = offsets[i], offsets[i+1] - offsets[i]
        if size <= 1 or start + size > len(data):
            results.append(None); continue
        mime_b  = data[start] & 0xFF
        compressed = mime_b >= 127
        if compressed:
            mime_b -= 127
        payload = data[start+1:start+size]
        if compressed:
            try:
                payload = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
            except Exception:
                payload = None
        mime_str = mime_types[mime_b] if mime_b < len(mime_types) else None
        results.append((mime_str, payload))
    return results


# ══════════════════════════════════════════════════════════════════════════════
# EXTRACTION ENGINES
# ══════════════════════════════════════════════════════════════════════════════

def _extract_overtaker_data(data, name, out_dir, resmap, count):
    """Extract audio from Overtaker pack."""
    saved = 0
    print(f"  [Overtaker] '{name}': {count} entries")
    for i in range(count):
        off    = struct.unpack_from('>H', data, i * 4)[0]
        length = struct.unpack_from('>H', data, i * 4 + 2)[0]
        if off + length > len(data):
            continue
        chunk = data[off:off+length]
        ext, fmt = detect_audio(chunk)
        if ext is None:
            continue
        base = os.path.splitext(os.path.basename(name))[0]
        mapped = resmap.get((base, i)) or resmap.get((base, None)) if resmap else None
        out_path = os.path.join(out_dir, mapped if mapped else f"{base}_track{i:02d}.{ext}")
        with open(out_path, 'wb') as f:
            f.write(chunk)
        print(f"    [{i:2d}] {fmt:8s}  {length:6d}b  -> {os.path.basename(out_path)}")
        saved += 1
    return saved


def _extract_gameloft_lzma(files, resinfo_name, out_dir, resmap):
    """Extract audio from Gameloft LZMA pack."""
    resinfo_data = files[resinfo_name]
    n = len(resinfo_data) // 10
    audio_entries = []
    for i in range(n):
        base = i * 10
        if resinfo_data[base] == 21:
            audio_entries.append({
                'subidx': resinfo_data[base+1],
                'file_num': resinfo_data[base+7],
                'subres': struct.unpack_from('>H', resinfo_data, base+8)[0],
            })

    if not audio_entries:
        return 0

    # Determine pack filename from the first audio entry
    pack_name = str(audio_entries[0]['file_num'])
    if pack_name not in files:
        print(f"  [Gameloft LZMA] Pack '{pack_name}' not found")
        return 0

    raw = files[pack_name]
    try:
        pos = 0
        count  = struct.unpack_from('<H', raw, pos)[0]; pos += 2
        chunks = struct.unpack_from('<H', raw, pos)[0]; pos += 2
        pos += chunks * 2
        if pos + (count + 1) * 4 > len(raw):
            print(f"  [Gameloft LZMA] ERROR: pack '{pack_name}' format mismatch")
            return 0
        R = [struct.unpack_from('<I', raw, pos + i*4)[0] for i in range(count+1)]
        pos += (count+1)*4
    except struct.error as e:
        print(f"  [Gameloft LZMA] ERROR reading pack '{pack_name}': {e}")
        return 0

    resources = {}
    for i in range(count):
        if R[i] >= len(raw) or R[i+1] > len(raw):
            continue
        chunk = raw[R[i]:R[i+1]]
        if not chunk:
            continue
        bL, payload = chunk[0] & 0xFF, chunk[1:]
        if bL >= 127:
            try:
                payload = lzma.decompress(payload, format=lzma.FORMAT_ALONE)
            except Exception:
                payload = None
        resources[i] = payload

    print(f"  [Gameloft LZMA] ResInfo={resinfo_name}, pack='{pack_name}', "
          f"{len(audio_entries)} audio entries")
    saved = 0
    for entry in audio_entries:
        subres, slot = entry['subres'], entry['subidx']
        if subres not in resources or resources[subres] is None:
            continue
        data = resources[subres]
        ext, fmt = detect_audio(data)
        if ext is None:
            fb = data[0] if data else 0
            if   fb == 0x4D: ext, fmt = 'mid', 'MIDI'
            elif fb == 0x52: ext, fmt = 'wav', 'WAV'
            elif fb == 0x23: ext, fmt = 'amr', 'AMR'
            else: continue
        mapped = (resmap.get(('gameloft', slot)) or
                  resmap.get(('gameloft', None))) if resmap else None
        out_path = os.path.join(out_dir,
            mapped if mapped else f"gameloft_slot{slot:02d}_res{subres:02d}.{ext}")
        with open(out_path, 'wb') as f:
            f.write(data)
        print(f"    [slot {slot:2d}] {fmt:8s}  {len(data):6d}b  -> {os.path.basename(out_path)}")
        saved += 1
    return saved


def _extract_igp(files, mime_table_name, out_dir, resmap):
    """Extract audio from Gameloft IGP packs."""
    mime_types = _parse_mime_table(files[mime_table_name])
    print(f"  [IGP] MIME table '{mime_table_name}': {mime_types}")
    saved = 0
    for name in sorted(files):
        if name == mime_table_name:
            continue
        resources = _parse_igp_pack(files[name], mime_types)
        if not resources:
            continue
        audio = [(i, mime, pay) for i, r in enumerate(resources)
                 if r and r[0] in ('audio/x-wav','audio/midi','audio/amr','audio/mpeg')
                 for mime, pay in [r] if r[1] and detect_audio(r[1])[0]]
        if not audio:
            continue
        base = os.path.splitext(os.path.basename(name))[0]
        print(f"  [IGP] Pack '{name}': {len(resources)} resources, {len(audio)} audio")
        for idx, mime, payload in audio:
            ext, fmt = detect_audio(payload)
            mapped = resmap.get((base, idx)) or resmap.get((base, None)) if resmap else None
            out_path = os.path.join(out_dir,
                mapped if mapped else f"{base}_track{idx:02d}.{ext}")
            with open(out_path, 'wb') as f:
                f.write(payload)
            print(f"    [{idx:3d}] {fmt:8s}  {len(payload):6d}b  -> {os.path.basename(out_path)}")
            saved += 1
    return saved


# ══════════════════════════════════════════════════════════════════════════════
# BLIND SCAN
# ══════════════════════════════════════════════════════════════════════════════

def _scan_bytes(data, entry_name, out_dir, resmap=None,
                min_mp3=4096, enable_mp3=False, skip_exts=None):
    """
    Scan buffer for audio and save found blocks.
    Returns the number of saved files.
    """
    src_ext = os.path.splitext(entry_name)[1].lower()
    if skip_exts and src_ext in skip_exts:
        return 0

    # Determine if the file is "noisy"
    noisy = (src_ext in {'.png','.jpg','.jpeg','.gif','.bmp','.class','.MF'}
             or _is_noisy_container(data))

    # Fast path: the entire file is audio
    ext_direct, fmt_direct = detect_audio(data)
    if ext_direct is not None and ext_direct not in ('mp3', 'awb'):
        length_check = (_midi_length(data, 0) if ext_direct == 'mid'
                        else _wav_length(data, 0) if ext_direct == 'wav'
                        else None)
        if length_check is not None and abs(length_check - len(data)) <= 1:
            base = os.path.splitext(os.path.basename(entry_name))[0]
            mapped = resmap.get((base, 0)) or resmap.get((base, None)) if resmap else None
            out_path = os.path.join(out_dir,
                mapped if mapped else f"{base}.{ext_direct}")
            with open(out_path, 'wb') as f:
                f.write(data)
            print(f"  [  0] off=0x000000  len={len(data):7d}  {fmt_direct:10s}"
                  f"  -> {os.path.basename(out_path)}")
            return 1

    # Full scan
    found = []
    i = 0
    while i < len(data) - 4:
        matched = False
        for magic, ext, fmt in AUDIO_MAGIC:
            if data[i:i+len(magic)] != magic:
                continue
            # MP3: only if explicitly enabled and file is not noisy
            if ext == 'mp3':
                if not enable_mp3 or noisy:
                    continue
                if not _has_consecutive_mp3_frames(data, i, count=3):
                    continue
            elif noisy and ext != 'mid':
                # In noisy containers search for MIDI only
                continue

            if ext == 'mid':
                length = _midi_length(data, i)
            elif ext == 'wav':
                length = _wav_length(data, i)
            elif ext in ('amr', 'awb'):
                length = _amr_length(data, i)
            elif ext == 'mp3':
                length = _mp3_length(data, i, min_mp3)
            else:
                length = None

            if not length or length < 10:
                break
            if ext == 'mp3' and length < min_mp3:
                i += length; matched = True; break

            found.append((i, length, ext, fmt))
            i += length; matched = True; break

        if not matched:
            i += 1

    if not found:
        return 0

    base = os.path.splitext(os.path.basename(entry_name))[0]
    print(f"\n  [Scan] {entry_name}: {len(found)} audio blocks")
    saved = 0
    for idx, (offset, length, ext, fmt) in enumerate(found):
        chunk = data[offset:offset+length]
        mapped = resmap.get((base, idx)) or resmap.get((base, None)) if resmap else None
        out_path = os.path.join(out_dir,
            mapped if mapped else f"{base}_audio{idx:03d}.{ext}")
        with open(out_path, 'wb') as f:
            f.write(chunk)
        print(f"    [{idx:3d}] off=0x{offset:06X}  len={length:7d}  {fmt:10s}"
              f"  -> {os.path.basename(out_path)}")
        saved += 1
    return saved


# ══════════════════════════════════════════════════════════════════════════════
# MAIN SCAN FUNCTION
# ══════════════════════════════════════════════════════════════════════════════

def _is_valid_igp_pack(data):
    """Strict check: is the file a valid IGP pack (not ResInfo.bin)."""
    if len(data) < 10:
        return False
    total_res  = struct.unpack_from('<H', data, 0)[0]
    num_chunks = struct.unpack_from('<H', data, 2)[0]
    if total_res == 0 or total_res > 4096 or num_chunks == 0 or num_chunks > 64:
        return False
    hdr_size = 4 + num_chunks * 2
    min_data_start = hdr_size + (total_res + 1) * 4
    if min_data_start >= len(data):
        return False
    # First offset must be >= header size
    off0 = struct.unpack_from('<I', data, hdr_size)[0]
    if off0 < min_data_start or off0 >= len(data):
        return False
    return True


def _collect_files(source):
    """Collect all files from JAR, ZIP or directory. Return dict {name: bytes}."""
    files = {}
    if zipfile.is_zipfile(source):
        with zipfile.ZipFile(source, 'r') as zf:
            for name in zf.namelist():
                if not name.endswith('/'):
                    files[os.path.basename(name)] = zf.read(name)
    elif os.path.isdir(source):
        for fname in os.listdir(source):
            fpath = os.path.join(source, fname)
            if os.path.isfile(fpath):
                with open(fpath, 'rb') as f:
                    files[fname] = f.read()
    elif os.path.isfile(source):
        with open(source, 'rb') as f:
            files[os.path.basename(source)] = f.read()
    else:
        raise FileNotFoundError(f"Source not found: {source}")
    return files


def extract_scan(source, out_dir, resmap=None, min_mp3=4096,
                 enable_mp3=False, skip_exts=None):
    """
    Main extraction function. Automatically detects format and applies
    the appropriate engine for each file.
    """
    print(f"[J2ME Extractor] Source: {source}")
    os.makedirs(out_dir, exist_ok=True)

    files = _collect_files(source)
    print(f"[J2ME Extractor] Files: {len(files)}")
    if enable_mp3:
        print(f"[J2ME Extractor] MP3 enabled (min block size: {min_mp3}b, "
              f"validation: 3 consecutive frames)")
    else:
        print("[J2ME Extractor] MP3 disabled (use --mp3 to enable)")
    print()

    total = 0
    processed_as_pack = set()  # files already handled by engines

    # ── 1. Gameloft LZMA (ResInfo.bin) ───────────────────────────────────────
    # Check ResInfo only if file is NOT an IGP pack
    # (IGP packs can trigger false ResInfo match due to size coincidence)
    mime_types_pre = ['audio/x-wav', 'audio/midi']
    mt = next((n for n in files
               if '.' not in n and len(files[n]) < 512 and _is_igp_mime_table(files[n])), None)
    if mt:
        mime_types_pre = _parse_mime_table(files[mt])
    resinfo_name = next(
        (n for n in files if _detect_resinfo(files[n], n)),
        None)
    if resinfo_name:
        print(f"[Engine] Gameloft LZMA (found {resinfo_name})")
        n = _extract_gameloft_lzma(files, resinfo_name, out_dir, resmap)
        total += n
        # Mark ResInfo and pack as processed
        processed_as_pack.add(resinfo_name)
        rdata = files[resinfo_name]
        for i in range(len(rdata)//10):
            if rdata[i*10] == 21:
                processed_as_pack.add(str(rdata[i*10+7]))
        print()

    # ── 2. Gameloft IGP (MIME table + packs) ─────────────────────────────────
    mime_table_name = next(
        (n for n in files
         if '.' not in n and len(files[n]) < 512 and _is_igp_mime_table(files[n])),
        None)
    if mime_table_name and mime_table_name not in processed_as_pack:
        print(f"[Engine] Gameloft IGP (MIME table '{mime_table_name}' found)")
        # Mark all files that the IGP engine will handle
        mime_types_igp = _parse_mime_table(files[mime_table_name])
        for n2 in files:
            if _parse_igp_pack(files[n2], mime_types_igp):
                processed_as_pack.add(n2)
        processed_as_pack.add(mime_table_name)
        n = _extract_igp(files, mime_table_name, out_dir, resmap)
        total += n
        print()

    # ── 3. Each file individually ────────────────────────────────────────────
    for name in sorted(files):
        if name in processed_as_pack:
            continue
        data = files[name]

        # Overtaker format
        ot_count = _detect_overtaker(data)
        if ot_count:
            print(f"[Engine] Overtaker '{name}' ({ot_count} entries)")
            n = _extract_overtaker_data(data, name, out_dir, resmap, ot_count)
            total += n
            processed_as_pack.add(name)
            continue

        # Blind scan
        n = _scan_bytes(data, name, out_dir, resmap, min_mp3, enable_mp3, skip_exts)
        total += n

    print(f"\n[J2ME Extractor] Total extracted: {total} audio files")
    return total


# ══════════════════════════════════════════════════════════════════════════════
# UTILITY COMMANDS
# ══════════════════════════════════════════════════════════════════════════════

def load_resmap(map_path):
    resmap = {}
    if not map_path or not os.path.isfile(map_path):
        return resmap
    with open(map_path, 'r', encoding='utf-8') as f:
        for lineno, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                left, new_name = line.split('=', 1)
                new_name = new_name.strip()
                if not new_name:
                    continue
                left = left.strip()
                if ':' in left:
                    base, idx_str = left.rsplit(':', 1)
                    resmap[(base.strip(), int(idx_str))] = new_name
                else:
                    resmap[(left.strip(), None)] = new_name
            except Exception:
                print(f"  [map] Line {lineno} not recognized: {line!r}")
    return resmap


def generate_resmap(scan_out_dir, map_path):
    files = sorted(f for f in os.listdir(scan_out_dir)
                   if os.path.isfile(os.path.join(scan_out_dir, f)))
    if not files:
        print(f"ERROR: no files found in {scan_out_dir}")
        return

    pattern = re.compile(r'^(.+?)(?:_audio(\d+)|_track(\d+))?(\.\w+)$')
    lines = [
        "# Rename map file for j2me_audio_extractor.py",
        "# Format: filename:block_index=new_name.ext",
        "# Example: df67_0:0=chernobyl.mid",
        "",
    ]
    for fname in files:
        m = pattern.match(fname)
        if m:
            base = m.group(1)
            idx  = m.group(2) or m.group(3)
            if idx is not None:
                lines.append(f"{base}:{idx}=")
            else:
                lines.append(f"# (no index) {fname}")
        else:
            lines.append(f"# {fname}")

    with open(map_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    print(f"[genmap] Template written: {map_path} ({len(files)} files)")


def file_info(path):
    is_jar = zipfile.is_zipfile(path)
    if is_jar:
        files = _collect_files(path)
        print(f"JAR/ZIP: {path}  ({len(files)} files)\n")
        print(f"{'File':30s}  {'Size':8s}  {'Type':30s}  {'Audio':6s}")
        print("─" * 80)
        mime_types = ['audio/x-wav', 'audio/midi']
        for n in sorted(files):
            if _is_igp_mime_table(files[n]):
                mime_types = _parse_mime_table(files[n])
                break
        for name in sorted(files, key=lambda x: (x.split('.')[0].zfill(20), x)):
            d = files[name]
            if _detect_resinfo(d):
                ac = sum(1 for i in range(len(d)//10) if d[i*10]==21)
                print(f"  {name:28s}  {len(d):8d}  {'Gameloft ResInfo.bin':30s}  {ac:6d}")
            elif _is_igp_mime_table(d):
                print(f"  {name:28s}  {len(d):8d}  {'IGP MIME table':30s}")
            elif _parse_igp_pack(d, mime_types):
                res = _parse_igp_pack(d, mime_types)
                ac = sum(1 for r in res if r and detect_audio(r[1])[0])
                print(f"  {name:28s}  {len(d):8d}  {f'IGP pack ({len(res)} res.)':30s}  {ac if ac else '':6}")
            elif _detect_overtaker(d):
                n2 = _detect_overtaker(d)
                print(f"  {name:28s}  {len(d):8d}  {f'Overtaker ({n2} entries)':30s}")
            elif d[:4] == b'\xca\xfe\xba\xbe':
                print(f"  {name:28s}  {len(d):8d}  {'Java .class':30s}")
            elif d[:8] == b'\x89PNG\r\n\x1a\n':
                print(f"  {name:28s}  {len(d):8d}  {'PNG':30s}")
            elif detect_audio(d)[1]:
                print(f"  {name:28s}  {len(d):8d}  {detect_audio(d)[1]:30s}")
            else:
                pr = ''.join(chr(b) if 32<=b<127 else '.' for b in d[:6])
                print(f"  {name:28s}  {len(d):8d}  {d[:4].hex()} ({pr})")
        return

    with open(path, 'rb') as f:
        data = f.read()
    print(f"File: {path}  ({len(data)} bytes)")
    pr = ''.join(chr(b) if 32<=b<127 else '.' for b in data[:8])
    print(f"Magic: {data[:8].hex()}  ('{pr}')\n")
    if _detect_resinfo(data):
        ac = sum(1 for i in range(len(data)//10) if data[i*10]==21)
        print(f"Gameloft ResInfo.bin: {len(data)//10} entries, {ac} audio")
    elif _is_igp_mime_table(data):
        print(f"IGP MIME table: {_parse_mime_table(data)}")
    elif _detect_overtaker(data):
        print(f"Overtaker format: {_detect_overtaker(data)} entries")
    elif detect_audio(data)[1]:
        print(f"Audio file: {detect_audio(data)[1]}")
    else:
        print("Unknown format. Try: scan <file> <out_dir>")


# ══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def usage():
    print(__doc__)
    sys.exit(1)


def main():
    if len(sys.argv) < 2:
        usage()

    cmd  = sys.argv[1].lower()
    args = sys.argv[2:]

    if cmd == 'scan':
        if len(args) < 2:
            print("Usage: scan <source> <output_dir> [options]")
            sys.exit(1)
        source, out_dir = args[0], args[1]
        rest = args[2:]
        map_path, min_mp3, enable_mp3, skip_exts = None, 4096, False, set()

        i = 0
        while i < len(rest):
            if rest[i] == '--map' and i+1 < len(rest):
                map_path = rest[i+1]; i += 2
            elif rest[i] == '--min-mp3' and i+1 < len(rest):
                try:
                    min_mp3 = int(rest[i+1])
                except ValueError:
                    print("ERROR: --min-mp3 requires an integer"); sys.exit(1)
                i += 2
            elif rest[i] == '--mp3':
                enable_mp3 = True; i += 1
            elif rest[i] == '--skip-ext' and i+1 < len(rest):
                e = rest[i+1]
                skip_exts.add(e if e.startswith('.') else '.'+e)
                i += 2
            else:
                print(f"ERROR: unknown option {rest[i]!r}"); sys.exit(1)

        resmap = load_resmap(map_path)
        if resmap:     print(f"Map: {len(resmap)} rules from {map_path}")
        if skip_exts:  print(f"Skipping extensions: {sorted(skip_exts)}")
        extract_scan(source, out_dir, resmap, min_mp3, enable_mp3, skip_exts)

    elif cmd == 'genmap':
        if len(args) < 2:
            print("Usage: genmap <scan_output_dir> <mapfile.txt>"); sys.exit(1)
        generate_resmap(args[0], args[1])

    elif cmd == 'info':
        if len(args) < 1:
            print("Usage: info <file_or_jar>"); sys.exit(1)
        file_info(args[0])

    else:
        print(f"Unknown command: {cmd}")
        usage()


if __name__ == '__main__':
    main()

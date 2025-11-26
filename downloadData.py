#!/usr/bin/env python3
# coding: utf-8
"""
Pipeline robuste : lire download_archives.json -> télécharger (.zip) avec reprise/retries -> décompresser -> trier
CSV : assess_archives.csv avec colonnes id,archive_name,state
"""

import json
import os
import csv
import shutil
import zipfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, Tuple, List

# third-party
try:
    import requests
    from tqdm.auto import tqdm
except Exception as e:
    raise SystemExit("Dépendances manquantes. Installez: pip install requests tqdm") from e

# ------- CONFIG -------
ROOT = Path(".")
JSON_FILE = ROOT / "download_archives.json"
DOSSIER_ARCHIVES = ROOT / "archives"
DOSSIER_DATA = ROOT / "data"
DOSSIER_1985_2000 = DOSSIER_DATA / "1985-2000"
DOSSIER_2000_2022 = DOSSIER_DATA / "2000-2022"
CSV_LOG = ROOT / "assess_archives.csv"

# concurrency: nombre de archives traitées en parallèle (download + decompress)
MAX_WORKERS = 36  # <--- start conservative; augmente si tu veux

# retries & resume
MAX_RETRIES = 6
CHUNK_SIZE = 1024 * 1024  # 1MB
REQUEST_TIMEOUT = (10, 300)  # connect, read

# create dirs
for d in (DOSSIER_ARCHIVES, DOSSIER_1985_2000, DOSSIER_2000_2022):
    d.mkdir(parents=True, exist_ok=True)

csv_lock = threading.Lock()


# ------- CSV helpers -------
def load_status_csv(csv_path: Path) -> Tuple[Dict[str, Tuple[int, str]], int]:
    mapping = {}
    max_id = 0
    if not csv_path.exists():
        return mapping, 1
    with csv_path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        for row in reader:
            if not row:
                continue
            try:
                rid = int(row[0])
                name = row[1]
                state = row[2] if len(row) >= 3 else ""
            except Exception:
                continue
            mapping[name] = (rid, state)
            if rid > max_id:
                max_id = rid
    return mapping, max_id + 1


def write_full_status_csv(csv_path: Path, mapping: Dict[str, Tuple[int, str]]):
    tmp = csv_path.with_suffix(".tmp.csv")
    with tmp.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "archive_name", "state"])
        items = sorted(mapping.items(), key=lambda kv: kv[1][0])
        for name, (rid, state) in items:
            writer.writerow([rid, name, state])
    tmp.replace(csv_path)


def update_archive_state(mapping: Dict[str, Tuple[int, str]], csv_path: Path,
                         archive_name: str, state: str, next_id_holder: Dict[str, int]):
    with csv_lock:
        if archive_name in mapping:
            rid, _ = mapping[archive_name]
            mapping[archive_name] = (rid, state)
        else:
            rid = next_id_holder["next_id"]
            mapping[archive_name] = (rid, state)
            next_id_holder["next_id"] += 1
        write_full_status_csv(csv_path, mapping)
    print(f"📝 [{archive_name}] -> {state} (id={mapping[archive_name][0]})")


# ------- lire JSON d'archives -------
def load_archives_from_json(json_path: Path) -> List[Dict]:
    if not json_path.exists():
        raise FileNotFoundError(f"{json_path} introuvable.")
    with json_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    files_section = data.get("files", {})
    entries = files_section.get("entries", {})
    items = []
    for name, meta in entries.items():
        if not name.lower().endswith(".zip"):
            continue
        links = meta.get("links", {})
        url = links.get("content")
        size = meta.get("size")
        if not url:
            print(f"⚠️ Ignoring {name}: pas d'URL de content trouvée.")
            continue
        items.append({"name": name, "url": url, "size": size})
    return items


# ------- téléchargement avec resume & retries -------
def download_with_resume(url: str, dest: Path, expected_size: int = None, max_retries: int = MAX_RETRIES) -> bool:
    """
    Télécharge url -> dest en gérant reprise via Range et retries exponentiels.
    Écrit d'abord dans dest.with_suffix('.part') puis renomme.
    """
    part = dest.with_suffix(dest.suffix + ".part")  # example: file.zip.part
    attempt = 0

    while attempt < max_retries:
        attempt += 1
        try:
            session = requests.Session()
            headers = {}
            existing = part.stat().st_size if part.exists() else 0
            if existing > 0:
                # demander reprise
                headers['Range'] = f"bytes={existing}-"
                print(f"⤴️  Tentative de reprise pour {dest.name} (offset={existing}) [attempt {attempt}/{max_retries}]")

            with session.get(url, stream=True, headers=headers, timeout=REQUEST_TIMEOUT) as r:
                r.raise_for_status()
                # si serveur renvoie 200 alors il n'a pas supporté Range => si existing>0 on supprimer et redownload
                if existing > 0 and r.status_code == 200:
                    print(f"⚠️ Le serveur n'a pas supporté Range; suppression du .part et ré-essai (attempt {attempt}).")
                    try:
                        part.unlink()
                    except Exception:
                        pass
                    existing = 0
                # total size calculé : si Range used, Content-Range peut donner total
                total = expected_size
                # Content-Range exemple: bytes 100-999/1000
                cr = r.headers.get("Content-Range")
                if cr and "/" in cr:
                    try:
                        total = int(cr.split("/")[-1])
                    except Exception:
                        pass
                if total is None:
                    # fallback to Content-Length of response (may be remaining bytes)
                    cl = r.headers.get("Content-Length")
                    if cl:
                        try:
                            total = existing + int(cl)
                        except Exception:
                            total = None

                desc = f"Téléchargement {dest.name}"
                # pbar start = existing, total=total
                with tqdm(total=total, unit="B", unit_scale=True, unit_divisor=1024,
                          desc=desc, initial=existing, leave=True) as pbar:
                    mode = "ab" if existing > 0 else "wb"
                    with part.open(mode) as fw:
                        for chunk in r.iter_content(chunk_size=CHUNK_SIZE):
                            if chunk:
                                fw.write(chunk)
                                pbar.update(len(chunk))

            # after finishing the response, verify size if expected_size provided
            final_size = part.stat().st_size
            if expected_size and final_size != expected_size:
                print(f"⚠️ Taille mismatch pour {dest.name}: attendu={expected_size}, obtenu={final_size}")
                # try again (maybe server truncated) -> do not delete part, retry resume
                time.sleep(2 ** min(attempt, 6))
                continue

            # rename .part -> final
            part.replace(dest)
            print(f"✅ Téléchargement terminé pour {dest.name} (taille={dest.stat().st_size})")
            return True

        except requests.exceptions.RequestException as re:
            print(f"❌ Erreur réseau (attempt {attempt}/{max_retries}) pour {dest.name}: {re}")
        except Exception as e:
            print(f"❌ Erreur inattendue (attempt {attempt}/{max_retries}) pour {dest.name}: {e}")

        # backoff before retry
        sleep_time = 2 ** attempt
        print(f"⏳ Backoff {sleep_time}s avant nouvel essai pour {dest.name}...")
        time.sleep(sleep_time)

    # si on arrive ici => échec définitif
    print(f"❌ Échec définitif du téléchargement après {max_retries} tentatives pour {dest.name}")
    return False


# ------- décompression + tri (inchangé, mais conservé) -------
def classify_destination_by_name(filename: str) -> Path:
    nl = filename.lower()
    if "19852000" in nl or "1985-2000" in nl:
        return DOSSIER_1985_2000
    if "20002022" in nl or "2000-2022" in nl:
        return DOSSIER_2000_2022
    return Path("")


def extract_zip_and_classify(zip_path: Path) -> Tuple[bool, int, int]:
    base_name = zip_path.name
    temp_dir = zip_path.with_suffix("")  # archive.zip -> archive
    temp_dir = Path(str(temp_dir) + "_extracted")
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as z:
            members = [m for m in z.infolist() if not m.is_dir()]
            if members:
                for member in tqdm(members, desc=f"Extraction {base_name}", unit="file", leave=True):
                    z.extract(member, path=temp_dir)
        moved = 0
        ignored = 0
        files = [p for p in temp_dir.rglob("*") if p.is_file()]
        if files:
            for f in tqdm(files, desc=f"Tri {base_name}", unit="file", leave=True):
                dest_dir = classify_destination_by_name(f.name)
                if not dest_dir:
                    ignored += 1
                    continue
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / f.name
                if dest.exists():
                    moved += 1
                else:
                    shutil.move(str(f), str(dest))
                    moved += 1
        try:
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
        except Exception as e:
            print(f"⚠️ Nettoyage temporaire échoué pour {temp_dir}: {e}")
        return True, moved, ignored
    except Exception as e:
        print(f"❌ Erreur lors de l'extraction/tri de {zip_path}: {e}")
        try:
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
        except Exception:
            pass
        return False, 0, 0


# ------- worker -------
def worker_process(item: Dict, mapping: Dict[str, Tuple[int, str]],
                   csv_path: Path, next_id_holder: Dict[str, int]):
    name = item["name"]
    url = item["url"]
    size = item.get("size")
    dest_file = DOSSIER_ARCHIVES / name

    with csv_lock:
        entry = mapping.get(name)
        if entry and entry[1] == "Terminé":
            print(f"⤴️ SKIP (déjà Terminé) : {name}")
            return

    update_archive_state(mapping, csv_path, name, "Téléchargement", next_id_holder)
    ok_dl = download_with_resume(url, dest_file, expected_size=size, max_retries=MAX_RETRIES)
    if not ok_dl:
        update_archive_state(mapping, csv_path, name, "Erreur", next_id_holder)
        print(f"❌ Échec téléchargement pour {name}")
        return

    update_archive_state(mapping, csv_path, name, "Décompression", next_id_holder)
    ok_extract, moved, ignored = extract_zip_and_classify(dest_file)
    if not ok_extract:
        update_archive_state(mapping, csv_path, name, "Erreur", next_id_holder)
        print(f"❌ Échec décompression pour {name}")
        return

    update_archive_state(mapping, csv_path, name, "Terminé", next_id_holder)
    print(f"✅ {name} traité : déplacés={moved}, ignorés={ignored}")


# ------- MAIN -------
def main():
    print("🔎 Lecture de", JSON_FILE)
    items = load_archives_from_json(JSON_FILE)
    if not items:
        print("Aucun .zip trouvé dans le JSON.")
        return

    mapping, next_id = load_status_csv(CSV_LOG)
    next_id_holder = {"next_id": next_id}

    with csv_lock:
        for it in items:
            if it["name"] not in mapping:
                mapping[it["name"]] = (next_id_holder["next_id"], "")
                next_id_holder["next_id"] += 1
        write_full_status_csv(CSV_LOG, mapping)

    print(f"🔁 Lancement du traitement en parallèle (workers={MAX_WORKERS}) pour {len(items)} archives.")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
        futures = []
        for item in items:
            futures.append(exe.submit(worker_process, item, mapping, CSV_LOG, next_id_holder))

        if tqdm:
            for _ in tqdm(as_completed(futures), total=len(futures), desc="Archives complétées", unit="archive"):
                pass
        else:
            for fut in as_completed(futures):
                pass

    print("\n🎯 Pipeline terminé. Vérifie assess_archives.csv pour l'état final.")


if __name__ == "__main__":
    main()

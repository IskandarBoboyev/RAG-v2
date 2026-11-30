#!/usr/bin/env python3
import re
import sqlite3

DB = "/home/admin1/lingvo/backend/data/lingvo.db"
c = sqlite3.connect(DB)
c.row_factory = sqlite3.Row
cols = [r[1] for r in c.execute("pragma table_info(documents)")]
print("cols", cols)
q = """
select id, country_code, file_name, file_hash,
       ifnull(rag_indexed,0) as ri, ifnull(rag_chunks_count,0) as rc,
       substr(ifnull(title_uz,''),1,80) as title,
       substr(ifnull(translated_text,''),1,220) as tr
from documents
where lower(ifnull(translated_text,'')||ifnull(title_uz,'')||ifnull(full_text,'')||ifnull(headline,'')) like '%panjshir%'
   or lower(ifnull(translated_text,'')||ifnull(title_uz,'')||ifnull(full_text,'')) like '%панҷшир%'
   or lower(ifnull(translated_text,'')||ifnull(title_uz,'')||ifnull(full_text,'')) like '%panjsher%'
   or id in (146,141,143,140,142,22,24,25,166,147,151)
order by id
"""
rows = c.execute(q).fetchall()
print("FOUND", len(rows))
for r in rows:
    d = dict(r)
    print("---", d["id"], d["country_code"], "rag", d["ri"], d["rc"], (d["file_name"] or "")[:70])
    print("title:", d["title"])
    print("tr:", (d["tr"] or "").replace("\n", " ")[:200])
    print("hash:", (d["file_hash"] or "")[:20])

print("\nDUPE HASHES")
for r in c.execute(
    "select file_hash, group_concat(id) ids, count(*) n from documents group by file_hash having n>1"
):
    print(dict(r))

# near-duplicate titles
print("\nNEAR TITLE")
for r in c.execute(
    """
    select lower(substr(ifnull(title_uz, headline),1,60)) t, group_concat(id) ids, count(*) n
    from documents
    group by 1 having n>1 and length(t)>8
    """
):
    print(dict(r))

row = c.execute("select id, translated_text, title_uz, summary_uz from documents where id=166").fetchone()
if row:
    t = row["translated_text"] or ""
    print("\n166 EN words", len(re.findall(r"[A-Za-z]{4,}", t)), "PUBLIC" in t)
    print(t[:500])

row = c.execute(
    "select id, title_uz, summary_uz, substr(translated_text,1,400) t from documents where id=147"
).fetchone()
if row:
    blob = (row["title_uz"] or "") + (row["summary_uz"] or "") + (row["t"] or "")
    print("\n147 ** count", blob.count("**"))
    print(blob[:350])

print("\nTOTAL", c.execute("select count(*) from documents").fetchone()[0])
print("by cc", list(c.execute("select country_code, count(*) from documents group by country_code")))
print("rag0", c.execute("select count(*) from documents where ifnull(rag_chunks_count,0)=0").fetchone()[0])

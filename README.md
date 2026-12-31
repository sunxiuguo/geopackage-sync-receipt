# GeoPackage Sync Receipt

**An independent, read-only post-sync engineering preview for QGIS/QFieldSync workflows.**

Verify whether observable field edits reached the intended desktop GeoPackage after an existing **QFieldSync cable sync**. No upload, merge, recovery, repair, or modifications to any source files. Use the same QGIS/QField workflow you use today. The tool reports expected changed attributes and geometry plus feature inserts/deletes by stable survey UUID, never by the mutable internal numeric FID. It is an independent local diagnostic, not an official QField or QGIS project, not a replacement for synchronization, and not a certification of data integrity.

## Required inputs: three closed, complete snapshots of the same layer

1. **Base:** before field collection, preserve the actual package exported by QFieldSync (including its original `data.gpkg` and correct layer name). Close writers and make a consistent copy. Do not use a later desktop version as the base.
2. **Returned:** after collection, before synchronizing/pushing/pulling or overwriting any package, copy the entire returned QField project folder and its actual modified GeoPackage. Close writers first. The tool can only observe changes present in this returned file. Edits lost earlier, and edit sequences that net to the same value, are unknowable.
3. **Master:** complete the usual QFieldSync operation without altering the retained copies. In QGIS, open the intended **desktop project**, use the original target layer's Properties → Information/Source to identify its actual GeoPackage path and table/layer name, not just the display name and not an exported/mobile copy. Close the writer and copy that file to a third separate location. Do not copy/paste the returned survey file over the master.

Verify the snapshots contain the same complete logical layer, including the same spatial scope. A QFieldSync area-of-interest package, subset/filter, incomplete file, different survey region, or inconsistent capture cannot establish deletes or a complete check: **do not run with `--complete-scope` in these cases.** The flag is an operator assertion, not automatic proof of provenance. The tool refuses an unasserted scope, an empty returned layer with nonempty base is inconclusive even with the flag, and an unexplained master-only disappearance requires review. Hashes detect file change during our read; they cannot make three files a single atomic capture or establish their origin. No open/active SQLite database or WAL, SHM or journal sidecar is supported. Use an independently verified backup or consistent closed copy. One layer per invocation.

For feature identity, configure a text UUID field (e.g. QGIS `survey_uuid` default `uuid('WithoutBraces')`, do not apply default on update) **before** initial export. UUIDs must be unique, stable and present in all three layers. Numeric internal FID is never a substitute. The tool rejects malformed or duplicate UUIDs. Compare all actual user fields by matching names, field types/subtypes, widths and precision. If the ordinary offline package includes an extra internal field (e.g. `fid_1`), use explicit `--ignore fid_1` only after verifying this is not survey data. The receipt lists excluded fields per snapshot; unknown exclusion names fail. Geometry type and native CRS must match; comparison is **exact OGR-decoded ISO WKB** including coordinate order and dimensionality, not topological equivalence, reprojection, tolerance match or surveying accuracy. Null is distinct from a represented non-null geometry. Field defaults, constraints, related tables, attachments, styles, source transaction logs and QFieldCloud actual sync are not audited.

## Quick start with fictitious, real GeoPackages

Use Python 3 with the GDAL/OGR bindings from your QGIS installation (in our Debian test environment, `/usr/bin/python3`; do not install another native library stack blindly).

```sh
/usr/bin/python3 -m unittest -v test_gpkgverify.py
/usr/bin/python3 fixture.py demo
/usr/bin/python3 gpkgverify.py \
  --base demo/base.gpkg survey \
  --returned demo/mobile.gpkg survey_offline \
  --master demo/master-faulted.gpkg survey \
  --uuid survey_uuid --complete-scope --output review.json
# 2: 11 expected edit observations, six reflected, five unresolved.
# After independently checking the intended master snapshot in QGIS:
/usr/bin/python3 gpkgverify.py \
  --base demo/base.gpkg survey \
  --returned demo/mobile.gpkg survey_offline \
  --master demo/master-clean.gpkg survey \
  --uuid survey_uuid --complete-scope --output revised.json
# 0: all 11 observed mobile edits reflected; unrelated master changes remain visible.
QT_QPA_PLATFORM=offscreen /usr/bin/python3 test_qgis_provider.py
# Optional actual QGIS provider readback of a synthetic saved/reopened QGIS project.
```

In actual usage, replace the paths and exact layer names with the three retained snapshots. To open them in QGIS, load each specific table through the GeoPackage provider, label the layers clearly (BASE, RETURNED, MASTER) and use Select by Expression with the receipt's stable UUID. The receipt uses lowercase dashed UUIDs; new fields with the default above can use exact equality, e.g. `"survey_uuid" = '00000000-0000-0000-0000-000000000008'`. Existing fields may instead use QGIS's default brace-wrapped `uuid()` or compact `uuid('Id128')`. To locate these standard UUID formats without changing any stored keys, use the following read-only expression, replacing only the field name and report UUID:

```qgis
replace(replace(replace(lower("survey_uuid"), '{', ''), '}', ''), '-', '')
= replace('00000000-0000-0000-0000-000000000008', '-', '')
```

Select the RETURNED layer first: the synthetic missing insert above should select exactly one feature there and zero in the faulted MASTER. Zero or multiple hits where you expected one require investigation; never rewrite existing keys to make the lookup work. This expression is tested for standard dashed, brace-wrapped and compact Id128 UUIDs in QGIS 3.40.6; other custom storage formats may need a corresponding read-only lookup. This lets the operator locate and manually review the relevant records in the existing project. For a deletion candidate, examine the base and master before taking action. Never apply this report as a change set; preserve unresolved source files, investigate the correct target and sync logs, and decide corrective action using QField/QGIS separately. No automatic correction is added.

### Reproduce the missing-insert map

The following native QGIS render comes from the generated fictitious receipt above. The same normalized UUID is selected once in RETURNED and zero times in MASTER. The map extents are identical; the orange point marks the returned feature, not a real survey coordinate.

![Fictitious native QGIS comparison: one selected returned feature, zero selected master features](docs/lookup-demo.png)

To reproduce the illustration using the already-created **synthetic** `demo` folder and `review.json`:

```sh
QT_QPA_PLATFORM=offscreen /usr/bin/python3 render_lookup.py demo review.json lookup.png
```

The optional script checks the expected fixture counts and input hashes, uses the actual QGIS provider, and refuses to overwrite an existing output. It is only a demonstration of the receipt-to-layer-review step, not a general map generator or real field-device sync test. No basemap or external service is contacted. Linux QGIS 3.40.6 produced the illustrated native render; font and rendering details may differ on other systems.

## Receipt interpretation

The JSON contains file roles, exact paths/layer names, feature counts, file SHA-256, excluded and checked fields, UUID, field name, kind and status for each expected edit observation, plus unrelated master differences. No raw attribute values or geometry coordinates are written. Insert/delete rows operate at feature level; existing-feature change comparisons operate at field or geometry level.

- **reflected** — the observed expected field value or whole inserted feature matches the master; expected deletion means the UUID is absent from master.
- **not_reflected** — master remains at the base state for that edit, e.g. the inserted UUID is absent.
- **divergent** — observed master differs from both base and returned, or an expected deleted feature persists modified; not proof of the cause or a specific competing edit.
- **missing_master_feature** — a returned edited feature is missing from the target master, with the expected changed fields listed.
- **master_only_change/insert/delete/field_change** — differences outside the observed mobile edits; they may be legitimate desktop edits and must not be overwritten. Unrelated master deletion triggers review. Different master fields are not falsely called conflicting when the intended mobile field reached master.

Exit 0: all observed mobile edits reflected under the supplied complete scope; not a synchronization certification. Exit 2: needs review. Exit 3: unusable/schema/scope/source/report error; don't trust partial output. Exit 4: no observed field edits, or empty returned layer with nonempty base, hence inconclusive. A JSON report file must be new; no overwrite. Use it only locally and don't share its UUID/source paths without necessary privacy review.

**Status:** engineering preview (synthetic GDAL/OGR 3.10.3 and QGIS 3.40.6 provider tested on Linux). The commands above are tested in that environment; Windows/macOS, actual QField sync transaction, mobile device, QFieldCloud setup, real survey dataset, user adoption and human time savings are not verified. See [EVIDENCE.md](EVIDENCE.md).

### Why a three-snapshot receipt?

Pairwise tools such as Change Describer can already describe differences and let an operator inspect original features. In an independent synthetic native QGIS comparison, both the expected and observed geometry moved one metre but in opposite directions; the two pairwise summaries gave the same movement description. This receipt correctly marked that geometry as divergent, using the original geometries rather than comparing descriptions. It also distinguished a missed field edit from an unrelated desktop edit on the same feature. This is a narrower post-check, not a claim that pairwise tools or Offline Merge Auditor are inferior.

| Generated demonstration | Expected edit observations | Reflected | Needs review |
|---|---:|---:|---:|
| Faulted master | 11 | 6 | 5 |
| Corrected synthetic copy | 11 | 11 | 0 |

No source files were modified. The second row is a separately generated positive control, not an automated repair.

### Safety and feedback

Use only trusted, closed snapshots. Whole-layer comparisons are held in memory; resource limits and adversarial GeoPackage handling have not been comprehensively assessed. Never run on an active production file. Reports include paths and UUIDs; keep them local. To report a problem here, supply a small fictitious reproduction, tested versions and expected versus observed classifications, not real survey data or sensitive locations.

Original source is MIT-licensed. GDAL and QGIS remain subject to their own licenses; no third-party source code is bundled. AI-assisted implementation and separate AI-assisted test review.

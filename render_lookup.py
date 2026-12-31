"""Render a fictitious GeoPackage receipt row through the native QGIS provider.

Run with QGIS's Python and a generated demo directory + review.json:
QT_QPA_PLATFORM=offscreen /usr/bin/python3 render_lookup.py DEMO REVIEW OUTPUT.png

No GUI session, network access, map service, or real survey data required.
"""
from pathlib import Path
import hashlib
import json
import sys
from tempfile import TemporaryDirectory
from qgis.core import (
    QgsApplication, QgsMapSettings, QgsMapRendererParallelJob, QgsMarkerSymbol,
    QgsRectangle, QgsVectorLayer,
)
from qgis.PyQt.QtCore import QByteArray, QBuffer, QIODevice, QSize
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    demo, receipt_path, output = map(Path, sys.argv[1:])
    if output.exists():
        raise FileExistsError(output)
    receipt = json.loads(receipt_path.read_text())
    key = "00000000-0000-0000-0000-000000000008"
    require(receipt["status"] == "REVIEW_REQUIRED", "Expected the faulted synthetic receipt")
    require(receipt["counts"] == {
        "reflected": 6, "divergent": 2, "not_reflected": 2,
        "missing_master_feature": 1,
    }, "Unexpected synthetic counts")
    require(any(row["uuid"] == key and row["kind"] == "insert"
                and row["status"] == "not_reflected" for row in receipt["records"]),
            "Expected insert is not present in the receipt")
    roles = [
        ("RETURNED", demo / "mobile.gpkg", "survey_offline", 1),
        ("MASTER", demo / "master-faulted.gpkg", "survey", 0),
    ]
    before = {p: sha(p) for _, p, _, _ in roles}
    for role, p, name, _ in roles:
        require(any(r["role"] == role.lower() and r["layer"] == name
                    and r["sha256"] == before[p] for r in receipt["inputs"]),
                f"Receipt hash or layer mismatch: {role}")
    profile = TemporaryDirectory(prefix="qgis-synthetic-map-")
    app = QgsApplication([], False, profile.name)
    app.initQgis()
    layers = []
    try:
        expression = (
            'replace(replace(replace(lower("survey_uuid"), \'{\', \'\'), '
            "'}', ''), '-', '') = replace('" + key + "', '-', '')"
        )
        panels = []
        for role, p, name, expected in roles:
            layer = QgsVectorLayer(f"{p}|layername={name}", role, "ogr")
            require(layer.isValid(), f"Invalid synthetic layer: {role}")
            layers.append(layer)
            layer.renderer().setSymbol(QgsMarkerSymbol.createSimple({
                "name": "circle", "color": "#8293ad", "outline_color": "#213e5a",
                "outline_width": "0.4", "size": "5",
            }))
            layer.selectByExpression(expression)
            require(layer.selectedFeatureCount() == expected, f"Unexpected selection count: {role}")
            if expected:
                feature = layer.selectedFeatures()[0]
                selected_point = feature.geometry().asPoint()
                require((selected_point.x(), selected_point.y()) == (8.0, 16.0),
                        "Unexpected synthetic point")
            settings = QgsMapSettings()
            settings.setLayers([layer])
            settings.setDestinationCrs(layer.crs())
            settings.setExtent(QgsRectangle(5.5, 11.0, 10.5, 21.0))
            settings.setOutputSize(QSize(440, 420))
            settings.setBackgroundColor(QColor("#edf3f7"))
            settings.setSelectionColor(QColor("#ea821d"))
            job = QgsMapRendererParallelJob(settings)
            job.start()
            job.waitForFinished()
            require(not job.errors(), f"Native render failed: {role}")
            panel = job.renderedImage()
            require(not panel.isNull(), f"Empty native render: {role}")
            panels.append(panel)
        require(before == {p: sha(p) for _, p, _, _ in roles}, "Input bytes changed")
        canvas = QImage(976, 644, QImage.Format_RGB32)
        canvas.fill(QColor("#ffffff"))
        painter = QPainter(canvas)
        painter.setPen(QColor("#122e4d"))
        painter.setFont(QFont("Sans Serif", 18, QFont.Bold))
        painter.drawText(28, 40, "One expected insert, absent from the master")
        painter.setFont(QFont("Sans Serif", 10))
        painter.drawText(28, 65, "Fictitious fixture • native QGIS GeoPackage render (not a field-device sync)")
        for i, ((role, _, _, n), panel) in enumerate(zip(roles, panels)):
            x = 28 + i * 480
            painter.setFont(QFont("Sans Serif", 14, QFont.Bold))
            painter.drawText(x, 104, role)
            painter.setFont(QFont("Sans Serif", 11))
            painter.drawText(x + 258, 104, f"{n} selected")
            painter.drawImage(x, 118, panel)
            painter.setPen(QColor("#52667c"))
            painter.drawRect(x, 118, 440, 420)
            painter.setPen(QColor("#122e4d"))
        painter.setFont(QFont("Sans Serif", 11))
        painter.drawText(28, 564, "Receipt: 6 reflected / 2 divergent / 2 not reflected / 1 missing master feature")
        painter.drawText(28, 589, "UUID …0008 in both native layer lookups; orange marks the returned feature.")
        painter.drawText(28, 614, "The audit and selection did not change the input bytes.")
        painter.end()
        png = QByteArray()
        buffer = QBuffer(png)
        require(buffer.open(QIODevice.WriteOnly), "Could not open image buffer")
        require(canvas.save(buffer, "PNG"), "Could not encode PNG")
        buffer.close()
        # Exclusive creation also refuses a dangling symlink or a concurrent writer.
        with output.open("xb") as f:
            f.write(bytes(png))
        print(json.dumps({
            "returned_selected": 1, "master_selected": 0,
            "receipt_counts": receipt["counts"], "input_hashes_unchanged": True,
        }))
    finally:
        # Release Python references to native layers, jobs and map settings
        # before tearing down the QGIS provider registry.
        job = settings = layer = feature = None
        layers.clear()
        import gc
        gc.collect()
        app.exitQgis()
        profile.cleanup()


if __name__ == "__main__":
    main()

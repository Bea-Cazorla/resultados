"""Regions of the report, from the GeoTIFFs of two exploratory runs of burn_severity (dNBR of Sentinel-2): the
perimeter of the fire of September 2021, that of the fire of Pujerra of June 2022, and a ring of unburned
surroundings 1-3 km around the fire of 2021 without the fire of 2022.

Perimeter of a fire: pixels with dNBR >= 0.1 (USGS class 1 to 4), patches under 20 ha removed (8-connected), the
biggest patch, closed with 30 m (gaps under 60 m), holes under 25 ha filled and simplified with 20 m.

The features are named so that their alphabetical order is that of time (the viewer lists the regions of some
results in that order). Writes OUT.geojson and OUT_2022.geojson, the same regions with the fire of 2022 first (for
the result of its severity, whose chart shows the first region).

Usage: python perimeter.py dnbr_2021.tif dnbr_2022.tif OUT"""
import json
import sys

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()


def patches(tif):
	ds = gdal.Open(tif)
	sev = ds.GetRasterBand(2).ReadAsArray()
	m = gdal.GetDriverByName('MEM').Create('', ds.RasterXSize, ds.RasterYSize, 1, gdal.GDT_Byte)
	m.SetGeoTransform(ds.GetGeoTransform())
	m.SetProjection(ds.GetProjection())
	m.GetRasterBand(1).WriteArray(((sev >= 1) & (sev <= 4)).astype(np.uint8))
	gdal.SieveFilter(m.GetRasterBand(1), None, m.GetRasterBand(1), 2000, 8)
	srs = osr.SpatialReference()
	srs.ImportFromWkt(ds.GetProjection())
	v = ogr.GetDriverByName('MEM').CreateDataSource('')
	lyr = v.CreateLayer('p', srs, ogr.wkbPolygon)
	lyr.CreateField(ogr.FieldDefn('v', ogr.OFTInteger))
	gdal.Polygonize(m.GetRasterBand(1), None, lyr, 0, ['8CONNECTED=8'])
	big = sorted((f.GetGeometryRef().Clone() for f in lyr if f.GetField('v') == 1 and f.GetGeometryRef().GetArea() > 2e5),
	             key=lambda g: -g.GetArea())
	return big, srs


def fill(poly, min_ha):
	out = ogr.Geometry(ogr.wkbPolygon)
	out.AddGeometry(poly.GetGeometryRef(0))
	for i in range(1, poly.GetGeometryCount()):
		p = ogr.Geometry(ogr.wkbPolygon)
		p.AddGeometry(poly.GetGeometryRef(i))
		if p.GetArea() / 1e4 >= min_ha:
			out.AddGeometry(poly.GetGeometryRef(i))
	return out


def perimeter(g):
	g = g.Buffer(30).Buffer(-30)
	parts = [g] if g.GetGeometryType() == ogr.wkbPolygon else [g.GetGeometryRef(i) for i in range(g.GetGeometryCount())]
	out = None
	for p in parts:
		if p.GetArea() > 1e6:
			p = fill(p, 25)
			out = p if out is None else out.Union(p)
	return out.SimplifyPreserveTopology(20)


big21, srs = patches(sys.argv[1])
big22, srs22 = patches(sys.argv[2])
assert srs.IsSame(srs22), 'both GeoTIFFs must have the same CRS'
fire21, fire22 = perimeter(big21[0]), perimeter(big22[0])
overlap = fire21.Intersection(fire22).GetArea() / 1e4
burned21 = fire21.Difference(fire22)
ring = fire21.Buffer(3000, 4).Difference(fire21.Buffer(1000, 4)).Difference(fire22.Buffer(200, 2))
for g in big21[1:]:  # other patches with dNBR >= 0.1 in the autumn of 2021 (> 20 ha)
	ring = ring.Difference(g.Buffer(200, 2))
ring = ring.SimplifyPreserveTopology(30)
print(f'fire 2021 {fire21.GetArea() / 1e4:.0f} ha, fire 2022 {fire22.GetArea() / 1e4:.0f} ha, overlap {overlap:.0f} ha')
wgs = osr.SpatialReference()
wgs.ImportFromEPSG(4326)
wgs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
tr = osr.CoordinateTransformation(srs, wgs)
feats = []
for name, g in (('Burned in 2021 (September)', burned21), ('Burned in 2022 (June, Pujerra)', fire22.Difference(fire21)),
                ('Unburned surroundings (1-3 km)', ring)):
	print(f'{name}: {g.GetArea() / 1e4:.0f} ha')
	g = g.Clone()
	g.Transform(tr)
	feats.append({'type': 'Feature', 'properties': {'name': name},
	              'geometry': json.loads(g.ExportToJson(['COORDINATE_PRECISION=5']))})
crs = {'type': 'name', 'properties': {'name': 'urn:ogc:def:crs:OGC:1.3:CRS84'}}
for suffix, order in (('', feats), ('_2022', [feats[1], feats[0], feats[2]])):
	json.dump({'type': 'FeatureCollection', 'name': f'{sys.argv[3]}{suffix}', 'crs': crs, 'features': order},
	          open(f'{sys.argv[3]}{suffix}.geojson', 'w'))

[out:json][timeout:120];
(
  way["amenity"="parking"](39.243,-76.730,39.268,-76.690);
  way["natural"="water"](39.243,-76.730,39.268,-76.690);
  way["leisure"~"pitch|sports_centre|track|playground"](39.243,-76.730,39.268,-76.690);
  way["landuse"~"grass|forest|meadow|recreation_ground|village_green|cemetery"](39.243,-76.730,39.268,-76.690);
  way["leisure"~"park|garden"](39.243,-76.730,39.268,-76.690);
);
out tags geom;


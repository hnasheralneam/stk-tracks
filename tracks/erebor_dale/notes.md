# Erebor & Dale — The Front Gate Run

- **Track ID** `erebor_dale`
- **Groups** Add-Ons
- **Designer** hna and Codex
- **Type** Three-lap circuit
- **Theme** A rebuilt slate-roofed Dale and its riverside quays, a cold mountain pass, and warm gold and orange light beneath Erebor.
- **Difficulty** Intermediate. Wide entries lead into a narrow mine corridor, a banked gold bend, and the launch.
- **Lap target** The expanded lap measures 1,801 m, including 954 m underground. The normal expert AI runs averaged 78–85 seconds per lap.
- **Route** Market straight → old ward ruins → Secret Door → forge descent → mine carts → molten gold hall → low gallery → Front Gate → river jump → Dale quay.
- **Elevation** Dale climbs from the quay to the upper terraces. The forge descent starts inside the Secret Door and the exit climbs before the jump drops back into town.
- **Hazards** Reset lava, moving mine carts, falling coins, and low stone lintels. The main road spans the valley as a game cannon flight.
- **Checklines** Eighteen checks mark the districts, mountain entrances, mine sectors, gate approach, and landing. Seven groups have paired checks on alternate routes. The start line closes the chain.
- **Constraints** Original geometry and textures with stock STK sky and music. Forward route only.

## Dale and the mountain

- Dale has 88 houses in the street blocks plus guildhalls, belfries, workshop yards, quay buildings, and hillside farms. Market Lane remains a signed alternate. The Upper Ward has a new masonry arch.
- The forge road overlooks a deeper hoist cavern with timber galleries, ore seams, and blue light. Dwarf carvers with animated picks work on stone reliefs across the warmer gallery.
- The two hidden shortcuts remain off the minimap. One crosses from outdoors into a concealed upper mountain tunnel and bypasses the main Secret Door. It saves 26 m. The other runs through the lower mines.
- Beveled architectural masonry, modeled roof trim, higher-sided rocks and trees, and toothed hoist wheels add mesh detail. The material palette uses 512 px color and normal maps.

## Build and play

Run the builder from this project with `blender -b -P tracks/erebor_dale/build_track.py`. It regenerates the Blender scene, ground and hazard textures, version 7 game files, and the preview images.

The current export is installed under the user add-ons track directory as `erebor_dale`. Start a three-lap race with `supertuxkart -N --track=addon_erebor_dale --ai=tux,gnu --laps=3`.

The gold is a banked surface with ordinary adhesion, so the slope invokes STK's sliding physics. The Front Gate uses a full-width jump trigger and a 76 m flight path aimed at the quay.

## Playtest log

- Earlier builds used an 871 m main circuit. The current route has 465 main driveline quads and 214 branch quads.
- SuperTuxKart 1.5 finished 36 three-lap kart runs with zero rescues across three seeds, including tests forced through each alternate route.
- The preview images are Blender renders of the scene exported for play.

### 2026-12-08 revision

- **Closed house shells.** Roofs are now closed slabs (tiled top, boarded soffit, fascia and capped gable ends) with outward winding, and awning undersides are doubled. This removes the see-through gaps STK's backface culling exposed at the gables and eaves.
- **Road width taper.** The upper Dale wards and terraces narrow to 11–11.6 m full width (half-width 5.5–5.8) between the Market and the mountain approach, then widen again towards the mine.
- **Twistier mine road.** The underground leg now deviates laterally from the straight controls with a smoothstep-enveloped 6 m sinusoid, giving medium R 70–120 m sweepers instead of the old straight run, while keeping the cannon launch straight.
- **Sign fix.** `MOLTEN GOLD HALL` was floating because `int(10.20*100)` truncated to 1019 and skipped the beam at t=10.20. The beam parity checks now use `round(t*100)`, so the lettering sits on its beam.
- **No mountain-side gaps.** The Scree Passage tunnel lining now runs to the branch rejoin (t=7.42), closing the unlined ring where the side channel meets the main cavern. The Miners Passage deck skirt deepens to the cavern floor over 12.3 < t < 15.16 instead of hanging 3.1 m of skirt over an 8–9 m void.
- **Grounded trees.** Roadside conifers are rooted with a `terrain_surface()` helper that mirrors the terrain mesh's road-flattening blend, so they no longer float above or sink below the verge.
- **More rock relief.** The corridor shell is sampled every 4.4 m with multi-octave lateral/vertical displacement and a third ridge octave; distant peaks keep their ribbed silhouettes.
- **Richer textures.** The strata maps gained pebbles, fissures, crag bands and fine flakes; the soil/grass maps gained blade speckle, clumps, clover and stronger tone variation.
- **Dwarf detail.** Carvers now have boots and legs, a tapered tunic, belt and pouches, pauldrons, two-bone arms with hands, a faceted head with brows, braided beard rings and three helmet variants.
- **Speleothems.** New `speleothem()` stalactites and stalagmites line the gold hall and lower gallery, complementing the large faceted roof spikes.
- **Ceiling closed at the junction.** The remaining sky gap was the *inside* of the Scree Passage rock lining and its mouth rim: those faces are wound outward, so STK's backface culling dropped them when seen from the cavern side. Lining panels and rim panels are now emitted in both windings, and the vault is continuous from the tunnel mouth through the gold hall.
- **Hanging speleothems actually hang.** `vault_ceiling(row, lateral)` mirrors the vault section polyline and returns the shell height above any lateral offset. Stalactites are anchored 0.45 m inside that surface and stalagmites 0.5 m under the trench floor, so none of them float below a rising dome, and both rows were lengthened and thickened (0.55–0.85 m widths) so they read from the cockpit.
- **Bigger town.** A third tier of streets sits on the open terraces outside the upper wards (lanes at 58 m and 74–75 m from the centreline, on both sides), raising the count from about 100 to 158 houses. The lanes are staggered against the inner blocks, skip the civic square, river channel and road clearance. Each outer house samples the ground at all four footprint corners and carries its stone plinth 6 m below the lowest one, so nothing floats on the terraces.
- **Verified.** Headless build/export completes cleanly (244 objects, 301,633 faces); `--profile-laps=3` ran three laps at about 69 s each with zero rescues and no missing-texture or track warnings. Backface-culled Cycles renders of the junction, the hall and the town confirm a closed ceiling, attached stalactites and the denser skyline.

### 2026-12-09 revision — a wide line no longer costs a lap

- **Why it happened.** A gate only fires when the kart's frame-to-frame segment crosses its finite p1–p2 segment, and the lap line is only re-armed when the *last* group of the chain fires. Gates were sized `road half width + 0.45 m`, so running a metre wide anywhere — the Dale squares, the quay, a side street, the cannon landing — silently killed the lap counter for the rest of the race ("I missed an entire loop").
- **Wider gates.** Every checkline now spans `road half width + 6 m` (`GATE_VERGE`), so the shoulders, the squares and the quay apron are all inside the gate. At the Market start the gate is 28.8 m wide for a 16 m road.
- **One-miss tolerance.** `tools/stkexport.check_chain()` (shared with `umbc_campus`) post-processes the exported `scene.xml` so each structure arms the **next two** groups. One missed plane no longer breaks the chain; two in a row still stop it, so cutting a section is still caught. The `<cannon>` trigger is left alone.
- **Proof in the build.** `export_track()` now runs `tools/checkqa.py` on the staged export and refuses to export on failure. It replays the game's real state machine over the exported `quads.xml`/`graph.xml`/`scene.xml`: racing line, ±2…±8 m parallel lines, apex cuts ±4…±8 m, all three alternate routes at ±4…±8 m, and single 10 m and 16 m excursions at ~50 places around the lap. It also checks gate coverage, that no gate reaches a far-away part of the lap, that no gate end touches a neighbouring corridor, and that a lap cannot count before the driver has actually driven it.
- **Verified.** Build clean (1,818 m route, 470 ladder rows, 244 objects, 301,633 faces, 19-group chain thickened to 2-ahead); 26 checklines in 20 groups, 86 test lines all complete the lap. Headless `--profile-laps=3 --no-graphics`: three laps per kart in 227.8–244.0 s (76–81 s/lap), **0 rescues**, every lap counted, no checkline/driveline/texture warnings. Installed to `~/.local/share/supertuxkart/addons/tracks/erebor_dale/`.

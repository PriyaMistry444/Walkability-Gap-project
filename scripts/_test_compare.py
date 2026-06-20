"""Test get_route_pair directly."""
import sys, time
sys.path.insert(0, ".")

from src.routing import get_route_pair

ORIGIN = "200 N Spring St, Los Angeles, CA 90012"
DEST   = "800 W 1st St, Los Angeles, CA 90012"

print(f"Testing route pair: {ORIGIN} -> {DEST}")
t0 = time.time()
route_a, route_b, meta = get_route_pair(ORIGIN, DEST)
elapsed = time.time() - t0

print(f"Done in {elapsed:.1f}s")
print(f"Route A: {meta['total_length_m']:.0f}m, {meta['num_segments']} segs")
print(f"Route B: {meta['route_b_length_m']:.0f}m, {meta['num_segments_b']} segs")
print(f"Same route: {meta['same_route']}")

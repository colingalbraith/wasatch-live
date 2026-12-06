// Edit these before deploying.
window.SITE_CONFIG = {
  name: "Wasatch Live",                 // working name — change freely
  tagline: "Which canyon, and when to leave.",
  // 3D terrain: baked USGS 3DEP heightmap (rebuild/widen: tools/build_heightmap.py).
  terrainData: "data/terrain.json",
  // Fallback if the baked file is missing: AWS Terrain Tiles fetched live.
  terrainTiles: "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png",
  // Donations: your Ko-fi page, e.g. "https://ko-fi.com/yourname". Buttons stay hidden while empty.
  kofiLink: "https://ko-fi.com/pickles27",
  // Free push alerts (ntfy.sh). Topics are <ntfyPrefix>-<resort id> and <ntfyPrefix>-all.
  // Must match NTFY_PREFIX in .env on the machine running the collector.
  ntfyServer: "https://ntfy.sh",
  ntfyPrefix: "wasatch-live",
  refreshSeconds: 300,
};

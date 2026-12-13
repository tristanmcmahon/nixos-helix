# Helix activity lamps (candidate)

Install for attended preview only: `kpackagetool6 --type Plasma/Applet --install plasmoids/org.alienrobot.helixactivity` (use --upgrade if already installed). Add Helix Activity to the panel next to the existing hamStatus widget. Remove it and uninstall the package to roll back.

Three unlabeled lamps, LLM / CPU / GPU. Only the existing loopback Netdata agent is queried. Five-second asynchronous requests, one in flight, bounded timeout, GPU chart discovery at most once per minute on failure. CPU uses system.cpu, GPU uses the unique nvidia_smi.gpu_utilization context. Thresholds initially 10% CPU and 5% GPU. No extra sampler, process, port or daemon. Stale and missing samples are unknown. LLM deliberately remains unknown until a real inference-specific metric is established on Helix; no false idle. This is an incomplete candidate, not an accepted deployment. Check actual samples, Plasma rendering, idle cost, gaming, and inference before promotion.

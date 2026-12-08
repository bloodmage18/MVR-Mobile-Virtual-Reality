# Fallback for a broken NVIDIA driver install: prints the path of NVIDIA's Vulkan driver manifest
# (nv-vk64.json) ONLY when the driver did not register it (no VulkanDriverName on the adapter key).
# Prints nothing when the registration is fine: adding the manifest again would make the MX130
# show up twice in Vulkan and shift --gpu-index numbers.
#
# History: driver 582.28 was once installed without VulkanDriverName, so Vulkan apps (Godot) saw only
# the Intel GPU. Repaired 2026-11-16 by reinstalling the device from the driver store (see
# docs/GPU_NVIDIA.md). Note the env-var fallback adds the driver but NOT its Optimus present layers,
# so window capture of a game rendered that way stalls; use --video push in that case.
$class = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
foreach ($key in Get-ChildItem $class -ErrorAction SilentlyContinue) {
    $p = Get-ItemProperty $key.PSPath -ErrorAction SilentlyContinue
    if ($p.ProviderName -eq "NVIDIA" -and $p.OpenGLDriverName) {
        if ($p.VulkanDriverName) { exit 0 }          # registered properly: nothing to add
        $json = Join-Path (Split-Path $p.OpenGLDriverName) "nv-vk64.json"
        if (Test-Path $json) { Write-Output $json; exit 0 }
    }
}
exit 1

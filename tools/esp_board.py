# SPDX-License-Identifier: GPL-3.0-only
"""Check the SM8250 internal-storage nodes needed by the ESP firmware."""
import struct

from common import require
from fdt import properties


def validate_storage_tree(dtb):
    props = properties(dtb)

    def strings(path, key):
        raw = props.get((path, key), b'')
        require(raw.endswith(b'\0'), f'{path} needs {key}')
        return raw[:-1].split(b'\0')

    def cells(path, key):
        raw = props.get((path, key), b'')
        require(raw and len(raw) % 4 == 0, f'{path} needs valid cells in {key}')
        return list(struct.unpack(f'>{len(raw) // 4}I', raw))

    def enabled(path):
        while path:
            if props.get((path, 'status'), b'okay\0') not in (b'ok\0', b'okay\0'):
                return False
            path = path.rpartition('/')[0]
        return True

    require(b'xiaomi,pipa' in strings('/', 'compatible'), 'Expected a Xiaomi Pad 6 hardware tree')
    handles = {}
    for (path, key), _ in props.items():
        if key == 'phandle':
            refs = cells(path, key)
            require(len(refs) == 1 and 0 < refs[0] < 0xffffffff and refs[0] not in handles,
                    'Invalid or duplicate DT phandle')
            handles[refs[0]] = path

    def provider(handle, binding):
        path = handles.get(handle)
        require(path and enabled(path), f'Missing or disabled {binding.decode()} provider')
        require(binding in strings(path, 'compatible'), f'Unexpected provider for {binding.decode()}')
        return path

    controllers = [path for (path, key), raw in props.items() if key == 'compatible'
                   and b'qcom,sm8250-ufshc' in raw.split(b'\0') and enabled(path)]
    require(len(controllers) == 1, 'Expected one enabled internal SM8250 UFS controller')
    host = controllers[0]
    require(b'qcom,ufshc' in strings(host, 'compatible'), 'Missing U-Boot compatible for UFS')
    require(cells(host, 'reg') == [0, 0x1d84000, 0, 0x3000], 'Unexpected UFS controller range')
    phy_ref = cells(host, 'phys')
    require(len(phy_ref) == 1 and strings(host, 'phy-names') == [b'ufsphy'], 'Invalid UFS PHY link')
    phy = provider(phy_ref[0], b'qcom,sm8250-qmp-ufs-phy')
    require(cells(phy, '#phy-cells') == [0] and cells(phy, 'reg') == [0, 0x1d87000, 0, 0x1000],
            'Unexpected SM8250 UFS PHY range or arguments')

    # Pinned U-Boot requests PHY clocks by index and the controller clock by name.
    # GCC IDs come from dt-bindings/clock/qcom,gcc-sm8250.h.
    gcc = b'qcom,gcc-sm8250'
    rpmh = b'qcom,sm8250-rpmh-clk'
    host_clocks = {b'core_clk':(gcc, 162), b'bus_aggr_clk':(gcc, 6), b'iface_clk':(gcc, 161),
                   b'core_clk_unipro':(gcc, 171), b'ref_clk':(rpmh, 0), b'tx_lane0_sync_clk':(gcc, 170),
                   b'rx_lane0_sync_clk':(gcc, 168), b'rx_lane1_sync_clk':(gcc, 169)}
    phy_clocks = {b'ref':(rpmh, 0), b'ref_aux':(gcc, 166), b'qref':(gcc, 148)}
    for node, expected in ((host, host_clocks), (phy, phy_clocks)):
        names = strings(node, 'clock-names')
        refs = cells(node, 'clocks')
        require(len(refs) == 2 * len(expected) and len(names) == len(expected) and set(names) == set(expected),
                f'{node} has missing or unexpected clocks')
        if node == phy:
            require(names == list(expected), 'Unexpected UFS PHY clock order')
        for name, handle, index in zip(names, refs[::2], refs[1::2]):
            binding, clock_id = expected[name]
            clock = provider(handle, binding)
            require(cells(clock, '#clock-cells') == [1] and index == clock_id,
                    f'Incorrect {node} clock {name.decode()}')

    for node in (host, phy):
        domains = cells(node, 'power-domains')
        require(len(domains) == 2 and domains[1] == 4, 'Missing UFS PHY power domain')
        require(cells(provider(domains[0], gcc), '#power-domain-cells') == [1], 'Invalid UFS power domain')
    reset = cells(host, 'resets')
    require(len(reset) == 2 and reset[1] == 33 and strings(host, 'reset-names') == [b'rst'],
            'Missing SM8250 UFS host reset')
    require(cells(provider(reset[0], gcc), '#reset-cells') == [1], 'Invalid UFS reset controller')

    streams = cells(host, 'iommus')
    require(len(streams) == 6 and streams[0] == streams[3] and
            {(streams[1], streams[2]), (streams[4], streams[5])} == {(0xe0, 0), (0x4e0, 0)},
            'Incorrect UFS IOMMU stream IDs')
    smmu = provider(streams[0], b'qcom,smmu-500')
    require(cells(smmu, '#iommu-cells') == [2] and cells(smmu, 'reg')[:2] == [0, 0x15000000],
            'UFS needs the SM8250 apps SMMU')

from faction.session.tier import parse_vulkaninfo

INTEL = """Devices:
========
GPU0:
	apiVersion         = 1.3.289
	deviceType         = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
	deviceName         = Intel(R) Iris(R) Graphics 6100 (BDW GT3)
GPU1:
	deviceType         = PHYSICAL_DEVICE_TYPE_CPU
	deviceName         = llvmpipe (LLVM 19.1.0, 256 bits)
"""
SOFT = """GPU0:
	deviceType         = PHYSICAL_DEVICE_TYPE_CPU
	deviceName         = llvmpipe (LLVM 19.1.0, 256 bits)
"""

def test_intel_is_full():
    assert parse_vulkaninfo(INTEL)

def test_llvmpipe_only_is_lite():
    assert not parse_vulkaninfo(SOFT)

def test_empty_is_lite():
    assert not parse_vulkaninfo("")

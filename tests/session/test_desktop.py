from faction.session import desktop

def test_variant_ref():
    assert desktop.variant_ref("ghcr.io/o/f4cti0n-os:stable", "-gnome") == "ghcr.io/o/f4cti0n-os-gnome:stable"
    assert desktop.variant_ref("ghcr.io/o/f4cti0n-os-gnome:stable", "") == "ghcr.io/o/f4cti0n-os:stable"

def test_options_kde_recommended():
    opts = desktop.options()
    assert [o["id"] for o in opts if o["recommended"]] == ["kde"]

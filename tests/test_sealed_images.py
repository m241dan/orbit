from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.step_images import DigestSteps, build_hidden_image, build_variant_image

CONTRACT_BIND = BindMount("/state/contracts/c1/2", "/work/.orbit-contract", "read-only")
KEPT_BIND = BindMount("/state/checkouts/w1/kept-slow", KEPT_TARGET, "writable")


def test_a_variant_image_drops_the_kept_directory_and_keeps_its_read_only_binds() -> None:
    image = DigestSteps("sha256:a", (CONTRACT_BIND, KEPT_BIND))

    sealed = build_variant_image(image, "/c/coder", "spec", "/state/hidden-1")

    assert sealed.binds == (
        CONTRACT_BIND,
        BindMount("/state/hidden-1", "/c/coder/spec", "read-only"),
    )


def test_a_hidden_image_keeps_no_writable_bind_but_keeps_its_read_only_binds() -> None:
    image = DigestSteps("sha256:a", (KEPT_BIND, CONTRACT_BIND))

    sealed = build_hidden_image(image, "/c/coder", "/state/hidden-set-1")

    assert [bind.target for bind in sealed.binds] == [
        CONTRACT_BIND.target,
        "/c/coder/.orbit-hidden",
    ]
    assert [bind.mode for bind in sealed.binds] == ["read-only", "read-only"]

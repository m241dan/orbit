from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import KEPT_TARGET
from orbit.agent.domain.step_images import DigestSteps, add_step_binds, build_hidden_image


def test_a_sealed_hidden_image_keeps_no_writable_bind() -> None:
    kept = BindMount("/state/w1/kept-hidden-e2e", KEPT_TARGET, "writable")
    image = add_step_binds(DigestSteps("sha256:a"), (kept,))
    assert isinstance(image, DigestSteps)

    sealed = build_hidden_image(image, "/c/coder", "/state/hidden-set-1")

    writable = tuple(bind for bind in sealed.binds if bind.mode == "writable")
    assert writable == ()

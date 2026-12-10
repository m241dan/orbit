/** The hooks that draw again as the clock moves on. */

import { act, render } from "@testing-library/react";
import { FakeClock } from "../testing/fakes";
import { useClockedDrawing, useTicking } from "./ticking";

/** Shows the ticks `useTicking` counts on `clock` every 1000 ms while `running`. */
function Ticks({ clock, running }: { readonly clock: FakeClock; readonly running: boolean }) {
  return <output>{useTicking(clock, running, 1000)}</output>;
}

/** Shows what `draw` makes of `clock`'s time, moving every 1000 ms while it's under `until`. */
function Drawing({
  clock,
  draw,
  until,
}: {
  readonly clock: FakeClock;
  readonly draw: (now: number) => string;
  readonly until: string;
}) {
  return <output>{useClockedDrawing(clock, draw, (drawn) => drawn < until, 1000)}</output>;
}

test("ticks advance once per period while running", () => {
  const clock = new FakeClock();
  const { container } = render(<Ticks clock={clock} running={true} />);

  act(() => clock.advance(999));
  expect(container.textContent).toBe("0");
  act(() => clock.advance(1));
  expect(container.textContent).toBe("1");
  act(() => clock.advance(1000));
  expect(container.textContent).toBe("2");
  expect(clock.pendingDelays()).toEqual([1000]);
});

test("ticks arm no timer while not running", () => {
  const clock = new FakeClock();
  const { container } = render(<Ticks clock={clock} running={false} />);

  act(() => clock.advance(5000));

  expect(container.textContent).toBe("0");
  expect(clock.pendingDelays()).toEqual([]);
});

test("ticks stop and the pending timer is cancelled when running turns false", () => {
  const clock = new FakeClock();
  const { container, rerender } = render(<Ticks clock={clock} running={true} />);
  act(() => clock.advance(1000));

  rerender(<Ticks clock={clock} running={false} />);
  act(() => clock.advance(5000));

  expect(container.textContent).toBe("1");
  expect(clock.pendingDelays()).toEqual([]);
});

test("the pending timer is cancelled when the ticking component unmounts", () => {
  const clock = new FakeClock();
  const { unmount } = render(<Ticks clock={clock} running={true} />);

  unmount();

  expect(clock.pendingDelays()).toEqual([]);
});

test("a clocked drawing is drawn again every period while it moves", () => {
  const clock = new FakeClock();
  const draw = (now: number) => `${now}`;
  const { container } = render(<Drawing clock={clock} draw={draw} until="1002000" />);

  act(() => clock.advance(1000));
  expect(container.textContent).toBe("1001000");
  act(() => clock.advance(1000));
  expect(container.textContent).toBe("1002000");
  expect(clock.pendingDelays()).toEqual([]);
});

test("a clocked drawing is drawn again when draw changes", () => {
  const clock = new FakeClock();
  const { container, rerender } = render(
    <Drawing clock={clock} draw={(now) => `a${now}`} until="" />,
  );
  expect(container.textContent).toBe("a1000000");

  rerender(<Drawing clock={clock} draw={(now) => `b${now}`} until="" />);

  expect(container.textContent).toBe("b1000000");
  expect(clock.pendingDelays()).toEqual([]);
});

/** The toasts' state: adding each with a new id, and dismissing one by its id. */

import { addToast, dismissToast, NO_TOASTS } from "./toasts";

const DONE = { message: "Batch a finished.", severity: "information" } as const;
const STUCK = { message: "Batch b finished.", severity: "warning" } as const;

test("adding a toast shows it after the others, with a new id", () => {
  const toasts = addToast(addToast(NO_TOASTS, DONE), STUCK);

  expect(toasts).toEqual({
    shown: [
      { ...DONE, id: 1 },
      { ...STUCK, id: 2 },
    ],
    made: 2,
  });
});

test("a toast added after another is dismissed still gets a new id", () => {
  const toasts = addToast(dismissToast(addToast(NO_TOASTS, DONE), 1), STUCK);

  expect(toasts).toEqual({ shown: [{ ...STUCK, id: 2 }], made: 2 });
});

test("dismissing a toast removes only that one", () => {
  const toasts = dismissToast(addToast(addToast(NO_TOASTS, DONE), STUCK), 1);

  expect(toasts.shown).toEqual([{ ...STUCK, id: 2 }]);
});

test("dismissing an id not shown changes nothing shown", () => {
  const toasts = dismissToast(addToast(NO_TOASTS, DONE), 7);

  expect(toasts).toEqual({ shown: [{ ...DONE, id: 1 }], made: 1 });
});

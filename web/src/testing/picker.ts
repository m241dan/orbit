import { type AppState, INITIAL_STATE, reduce } from "../state/app";

type OpenPicker = Extract<AppState["picker"], { kind: "open" }>;

export const PICKER_OPENED = reduce(INITIAL_STATE, { kind: "pickerOpened" }).picker as OpenPicker;

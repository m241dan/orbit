/** The files chosen in `input`, emptying it so that choosing the same files again is a change too. */
export function takeChosenFiles(input: HTMLInputElement): File[] {
  const files = [...(input.files ?? [])];
  input.value = "";
  return files;
}

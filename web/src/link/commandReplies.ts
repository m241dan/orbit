const EXIT_STATUS = /^Exit status (\d+)\b/;

export function readExitStatus(reply: string): number | null {
  const exit = EXIT_STATUS.exec(reply);
  return exit === null ? null : Number(exit[1]);
}

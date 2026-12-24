type Openable = { readonly kind: "closed" } | { readonly kind: "open" };

type OpenOf<S extends Openable> = Extract<S, { readonly kind: "open" }>;

function isOpen<S extends Openable>(box: S): box is OpenOf<S> {
  return box.kind === "open";
}

export function changeOpen<S extends Openable>(box: S, change: (open: OpenOf<S>) => S): S {
  return isOpen(box) ? change(box) : box;
}

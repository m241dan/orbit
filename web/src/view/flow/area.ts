/** In pixels. */
export interface AreaSize {
  readonly width: number;
  readonly height: number;
}

/** In pixels from the view's top left corner. */
export interface ViewBox {
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
}

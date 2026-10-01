// Doble de `zustand` que registra cada store al crearse y lo devuelve a su
// estado inicial tras cada test (vitest.setup.ts lo activa con
// `vi.mock("zustand")`). Así ningún test hereda el estado que dejó otro.
import { afterEach, vi } from "vitest";
import type * as ZustandExportedTypes from "zustand";

export * from "zustand";

const { create: actualCreate, createStore: actualCreateStore } =
  await vi.importActual<typeof ZustandExportedTypes>("zustand");

const storeResetFns = new Set<() => void>();

function registrar<T>(store: {
  getInitialState: () => T;
  setState: (estado: T, reemplazar: true) => void;
}) {
  const estadoInicial = store.getInitialState();
  storeResetFns.add(() => {
    store.setState(estadoInicial, true);
  });
}

export const create = (<T>(
  inicializador?: ZustandExportedTypes.StateCreator<T>,
) => {
  const crearStore = (inicial: ZustandExportedTypes.StateCreator<T>) => {
    const store = actualCreate<T>(inicial);
    registrar(store);
    return store;
  };
  // `create<T>()(...)` (forma curried) y `create(...)` conviven en el código.
  return typeof inicializador === "function"
    ? crearStore(inicializador)
    : crearStore;
}) as typeof ZustandExportedTypes.create;

export const createStore = (<T>(
  inicializador?: ZustandExportedTypes.StateCreator<T>,
) => {
  const crearStore = (inicial: ZustandExportedTypes.StateCreator<T>) => {
    const store = actualCreateStore<T>(inicial);
    registrar(store);
    return store;
  };
  return typeof inicializador === "function"
    ? crearStore(inicializador)
    : crearStore;
}) as typeof ZustandExportedTypes.createStore;

afterEach(() => {
  storeResetFns.forEach((restablecer) => {
    restablecer();
  });
});

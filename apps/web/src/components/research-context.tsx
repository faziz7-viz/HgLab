"use client";
import { createContext, useContext, useReducer, type Dispatch, type ReactNode } from "react";
import { demoReducer, initialDemoState, type DemoAction, type DemoState } from "../lib/demo";
const ResearchContext=createContext<{state:DemoState;dispatch:Dispatch<DemoAction>}|null>(null);
export function ResearchProvider({children}:{children:ReactNode}) {
  const [state,dispatch]=useReducer(demoReducer,initialDemoState);
  return <ResearchContext.Provider value={{state,dispatch}}>{children}</ResearchContext.Provider>;
}
export function useResearch() {
  const value=useContext(ResearchContext);
  if (!value) throw new Error("Research context is unavailable.");
  return value;
}

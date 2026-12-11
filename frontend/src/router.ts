import { useEffect, useState } from "react";

const read = () => window.location.hash.replace(/^#/, "") || "/";

export function useRoute() {
  const [raw, setRaw] = useState(read());
  useEffect(() => {
    const on = () => { setRaw(read()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const [path, q] = raw.split("?");
  return { path, query: new URLSearchParams(q ?? "") };
}

export const navigate = (to: string) => { window.location.hash = to; };

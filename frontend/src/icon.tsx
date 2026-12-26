const paths = {
  star: "M12 2.5 15 9l7 .8-5.2 4.8 1.4 7L12 18l-6.2 3.6 1.4-7L2 9.8 9 9Z",
  user: "M16.5 7a4.5 4.5 0 1 1-9 0 4.5 4.5 0 1 1 9 0ZM3.5 21c0-9 17-9 17 0",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6",
  expand: "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  reset: "M4 4v6h6M4 10a8.5 8.5 0 1 1 1 7",
  left: "M4 4h16v16H4zM10 4v16",
  right: "M4 4h16v16H4zM14 4v16",
  plus: "M4 12h16M12 4v16",
  check: "m4 12 5 5L20 6",
  chat: "M5 4h14q2 0 2 2v10q0 2-2 2h-9l-6 4v-4q-1 0-1-2V6q0-2 2-2Z",
  bookmark: "M6 3h12v18l-6-4-6 4Z",
};

export function Icon({ name }: { name: keyof typeof paths }) {
  return <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">
    <path d={paths[name]} />
  </svg>;
}

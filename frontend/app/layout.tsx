import type { Metadata } from "next";

import "../src/styles.css";

export const metadata: Metadata = {
  title: "Timetable Generator",
  description: "Institutional timetable generation and scheduling",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

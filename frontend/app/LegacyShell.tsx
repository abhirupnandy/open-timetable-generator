"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { StrictMode, useState } from "react";

import { App } from "../src/App";
import { ToastProvider } from "../src/components/Toasts";

export default function LegacyShell() {
  const pathname = usePathname();
  const [queryClient] = useState(
    () => new QueryClient({ defaultOptions: { queries: { refetchOnWindowFocus: false, retry: 1 } } }),
  );

  return (
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
            <App pathname={pathname} />
        </ToastProvider>
      </QueryClientProvider>
    </StrictMode>
  );
}

import localFont from "next/font/local";

// The Latin subsets Google Fonts serves, kept here so that a build needs no network.
const display = localFont({
  variable: "--font-display",
  src: "./fonts/space-grotesk-latin.woff2",
  weight: "300 700",
});

const sans = localFont({
  variable: "--font-sans",
  src: "./fonts/ibm-plex-sans-latin.woff2",
  weight: "400 600",
});

const mono = localFont({
  variable: "--font-mono",
  src: [
    { path: "./fonts/ibm-plex-mono-latin-400.woff2", weight: "400" },
    { path: "./fonts/ibm-plex-mono-latin-500.woff2", weight: "500" },
    { path: "./fonts/ibm-plex-mono-latin-600.woff2", weight: "600" },
  ],
});

export const fontVariableClasses = `${display.variable} ${sans.variable} ${mono.variable}`;

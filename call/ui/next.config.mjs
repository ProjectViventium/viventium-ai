import nextEnv from '@next/env';
import path from 'node:path';

// (plain JavaScript: Next needs TypeScript and its compiler at every start to read a .ts one, and installs them by
// itself where they are missing. This folder is lib/paths.ts dataPath('call/ui'), whose rule for VX_HOME is this one)
if (process.env.VX_HOME)
  nextEnv.loadEnvConfig(path.join(path.resolve(process.env.VX_HOME), 'call', 'ui'));

// The page loads pictures, sound, film and frames, and sends its forms, only from and to its own address. A link opens
// when it is pressed. Only these are named, so the call's sockets, workers and scripts keep the browser's own rules,
// and its live sound has no address that a rule could refuse.
const OWN_ONLY = [
  "img-src 'self' data: blob:",
  "media-src 'self' data: blob:",
  "frame-src 'none'",
  "form-action 'self'",
  "object-src 'none'",
  "base-uri 'self'",
].join('; ');

/** @type {import('next').NextConfig} */
const nextConfig = {
  devIndicators: false, // no developer badge on the call screen
  distDir: process.env.NEXT_DIST_DIR || '.next', // (tests build beside the running page, never into it)
  // The page an app carries (tools/package/export.py, ship_page): Next writes a server of its own and copies the
  // libraries it runs on. Left out is what only a build or a development server opens, and the picture resizer.
  ...(process.env.VX_SHIP_PAGE === '1' && {
    output: 'standalone',
    outputFileTracingRoot: import.meta.dirname,
    outputFileTracingExcludes: {
      'next-server': [
        '**/node_modules/sharp/**',
        '**/node_modules/@img/**',
        '**/node_modules/typescript/**',
        '**/node_modules/react{,-dom}/**/*.development.js',
        '**/next/dist/build/swc/**',
        '**/next/dist/build/get-babel-config-file.js',
        '**/next/dist/server/dev/next-dev-server.js',
        '**/next/dist/server/lib/router-utils/setup-dev-bundler.js',
        '**/next/dist/server/next-typescript.js',
        '**/next/dist/telemetry/storage.js',
      ],
    },
  }),
  async rewrites() {
    return {
      beforeFiles: [{ source: '/samples/:file', destination: '/api/samples/:file' }],
    };
  },
  webpack(config) {
    // Update stages are built once. Keep only the runtime output on small disks.
    if (process.env.VX_UPDATE_BUILD === '1') config.cache = false;
    return config;
  },
  // Every page is asked for afresh. A page Next prerenders is sent as cacheable for a year (s-maxage), so a browser
  // can keep showing the previous build. Script filenames change with each build, so scripts keep their cache.
  async headers() {
    return [
      {
        source: '/((?!_next/static|_next/image|favicon).*)',
        headers: [
          { key: 'Cache-Control', value: 'no-store, must-revalidate' },
          { key: 'Content-Security-Policy', value: OWN_ONLY },
        ],
      },
    ];
  },
};

export default nextConfig;

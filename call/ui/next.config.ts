import type { NextConfig } from 'next';
import { createRequire } from 'node:module';
import { loadEnvConfig } from '@next/env';

const { dataPath } = createRequire(`${__dirname}/next.config.ts`)(
  './lib/paths.ts'
) as typeof import('./lib/paths');

if (process.env.VX_HOME) loadEnvConfig(dataPath('call/ui'));

const nextConfig: NextConfig = {
  devIndicators: false, // no developer badge on the call screen
  distDir: process.env.NEXT_DIST_DIR || '.next', // (tests build beside the running page, never into it)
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
        headers: [{ key: 'Cache-Control', value: 'no-store, must-revalidate' }],
      },
    ];
  },
};

export default nextConfig;

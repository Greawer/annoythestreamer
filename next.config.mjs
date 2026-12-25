import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/** @type {import('next').NextConfig} */
const backendUrl = process.env.ATS_BACKEND_URL || 'http://127.0.0.1:420';

const nextConfig = {
  distDir: process.env.NODE_ENV === 'development' ? '.next-dev' : '.next',
  eslint: {
    ignoreDuringBuilds: true,
  },
  images: {
    unoptimized: true,
  },
  webpack(config, { webpack }) {
    // Your own art: see "Private files and placeholders" in docs/CONFIGURATION.md.
    const localArt = fileURLToPath(new URL('./components/site-art.local.tsx', import.meta.url));
    if (existsSync(localArt)) {
      config.plugins.push(new webpack.NormalModuleReplacementPlugin(/^@\/components\/site-art$/, localArt));
    }
    return config;
  },
  async redirects() {
    return [
      { source: '/normalmeme', destination: '/imagememe', permanent: false },
      { source: '/normalmeme/:path*', destination: '/imagememe/:path*', permanent: false },
    ]
  },
  async rewrites() {
    return {
      beforeFiles: [
        {
          source: '/archive/:kind/download',
          destination: `${backendUrl}/archive/:kind/download`,
        },
        {
          source: '/img/meme/normalmeme/normalmeme-template.avif',
          destination: '/img/meme/imagememe/imagememe-template-placeholder.png',
        },
        {
          source: '/img/meme/normalmeme/normalmeme-template-placeholder.png',
          destination: '/img/meme/imagememe/imagememe-template-placeholder.png',
        },
        {
          source: '/img/meme/normalmeme/:path*',
          destination: '/img/meme/imagememe/:path*',
        },
        {
          source: '/img/:path*',
          destination: `${backendUrl}/img/:path*`,
        },
        {
          source: '/sounds/:path*',
          destination: `${backendUrl}/sounds/:path*`,
        },
      ],
      afterFiles: [
        {
          source: '/api/:path*',
          destination: `${backendUrl}/:path*`,
        },
      ],
    }
  },
}

export default nextConfig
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
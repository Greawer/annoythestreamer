const [mode, filePath] = process.argv.slice(2)

if (mode !== "clean" && mode !== "smudge") {
  throw new Error("Expected filter mode 'clean' or 'smudge'")
}
if (!filePath) {
  throw new Error("Expected a filtered file path")
}

const templatePaths = [
  [
    "facememe-template.png",
    "facememe-template-placeholder.png",
  ],
  [
    "imagememe-template.avif",
    "imagememe-template-placeholder.png",
  ],
  [
    "obsfilter-preview-template.png",
    "obsfilter-preview-template-placeholder.png",
  ],
  [
    "clicker-button.png",
    "clicker-button-placeholder.png",
  ],
  [
    "clicker-cursor.png",
    "clicker-cursor-placeholder.png",
  ],
  [
    "easter-egg.png",
    "easter-egg-placeholder.png",
  ],
  [
    "easter-egg.mp3",
    "easter-egg-placeholder.mp3",
  ],
  [
    "achievement/achievement.mp3",
    "achievement/achievement-placeholder.mp3",
  ],
  [
    "button/button.mp3",
    "button/button-placeholder.mp3",
  ],
  [
    "button/yay.mp3",
    "button/yay-placeholder.mp3",
  ],
  [
    "jumpscare/jumpscare.mp3",
    "jumpscare/jumpscare-placeholder.mp3",
  ],
  [
    Buffer.from("R3JlYXdlcmxpbmc=", "base64").toString(),
    "Streamerling",
  ],
  [
    Buffer.from("Z3JlYXdlcmxpbmc=", "base64").toString(),
    "streamerling",
  ],
]

let content = ""
for await (const chunk of process.stdin.setEncoding("utf8")) {
  content += chunk
}

const original = content
const normalizedFilePath = filePath.replaceAll("\\", "/")
if (normalizedFilePath === "next.config.mjs") {
  const expectedFilename = mode === "clean"
    ? "imagememe-template.avif"
    : "imagememe-template-placeholder.png"
  const replacementFilename = mode === "clean"
    ? "imagememe-template-placeholder.png"
    : "imagememe-template.avif"
  const rewritePattern = /(source: '\/img\/meme\/normalmeme\/normalmeme-template\.avif',\r?\n\s*destination: '\/img\/meme\/imagememe\/)(imagememe-template\.avif|imagememe-template-placeholder\.png)(')/
  let changed = false
  content = content.replace(rewritePattern, (match, prefix, filename, suffix) => {
    if (filename !== expectedFilename) {
      return match
    }
    changed = true
    return `${prefix}${replacementFilename}${suffix}`
  })
  if (!changed) {
    throw new Error(`Expected legacy Image Meme rewrite was not found for ${mode} filtering`)
  }
} else if (normalizedFilePath === "backend/obs_control.py") {
  const [source, replacement] = mode === "clean"
    ? ["'.env.obs'", "'.env.obs.example'"]
    : ["'.env.obs.example'", "'.env.obs'"]
  if (!content.includes(source)) {
    throw new Error(`Expected OBS config path was not found for ${mode} filtering`)
  }
  content = content.replace(source, replacement)
} else {
  for (const [actualPath, placeholderPath] of templatePaths) {
    const [source, replacement] = mode === "clean"
      ? [actualPath, placeholderPath]
      : [placeholderPath, actualPath]
    content = content.replaceAll(source, replacement)
  }
}

if (content === original) {
  throw new Error(`No template references were found for ${mode} filtering`)
}

process.stdout.write(content)

"use client";
// The demo video on Under the hood (P9). Cloudflare Pages answers a cached file whole (200, not 206 Partial Content),
// and a browser cannot seek a video its server will not serve in ranges. The file is small (2.5 MB), so the first play
// or seek fetches it once and plays it from memory, where every seek works. Meanwhile the plain file plays, so nothing
// waits, and a visitor who never presses play downloads nothing.
import { useEffect, useRef } from "react";

const SRC = "/snapshot/demo.mp4";

export function DemoVideo({ className }: { className: string }) {
  const ref = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    let url: string | undefined;
    let cancelled = false;

    function load() {
      video!.removeEventListener("play", load);
      video!.removeEventListener("seeking", load);
      fetch(SRC)
        .then((response) => (response.ok ? response.blob() : Promise.reject(response.status)))
        .then((blob) => {
          if (cancelled) return;
          url = URL.createObjectURL(blob);
          // Swap the source without losing the viewer's place
          const { currentTime, paused } = video!;
          video!.src = url;
          video!.currentTime = currentTime;
          if (!paused) void video!.play();
        })
        .catch(() => {}); // the plain file still plays; only seeking stays limited
    }

    video.addEventListener("play", load);
    video.addEventListener("seeking", load);
    return () => {
      cancelled = true;
      video.removeEventListener("play", load);
      video.removeEventListener("seeking", load);
      if (url) URL.revokeObjectURL(url);
    };
  }, []);

  return (
    <video ref={ref} className={className} src={SRC} controls preload="metadata" poster="/snapshot/demo.jpg" playsInline>
      <a href={SRC}>Download the demo video (MP4)</a>
    </video>
  );
}

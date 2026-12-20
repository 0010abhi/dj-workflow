import { useEffect, useRef, useState } from 'react'
import { api, type Track } from '../api/client'
import { displayTitle, duration, hue, initials } from '../lib/format'

interface Props {
  track: Track | null
  /** Bumped every time the user asks to play, so re-playing the same track restarts it. */
  playKey: number
  onNext: () => void
  onPrev: () => void
}

export function Player({ track, playKey, onNext, onPrev }: Props) {
  const audio = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [dur, setDur] = useState(0)
  const [volume, setVolume] = useState(() => Number(localStorage.getItem('djpipe.volume') ?? 0.8))

  // Keyed on the id, not the object: editing the playing track (rating, tags) must not restart it.
  const trackId = track?.id
  useEffect(() => {
    const a = audio.current
    if (!a || trackId == null) return
    a.src = api.audioUrl(trackId)
    a.play().catch(() => setPlaying(false))
  }, [trackId, playKey])

  useEffect(() => {
    if (audio.current) audio.current.volume = volume
    localStorage.setItem('djpipe.volume', String(volume))
  }, [volume])

  const toggle = () => {
    const a = audio.current
    if (!a || !track) return
    if (a.paused) a.play()
    else a.pause()
  }

  // Space = play/pause (unless typing).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName
      if (e.code === 'Space' && tag !== 'INPUT' && tag !== 'TEXTAREA') {
        e.preventDefault()
        toggle()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  const h = track ? hue(track.artist || track.filename) : 0
  return (
    <footer className="player">
      <audio
        ref={audio}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
        onLoadedMetadata={(e) => setDur(e.currentTarget.duration)}
        onEnded={onNext}
      />
      <div className="now">
        {track ? (
          <>
            <div
              className="cover tiny"
              style={{ background: `linear-gradient(135deg, hsl(${h} 70% 45%), hsl(${(h + 60) % 360} 70% 25%))` }}
            >
              <span>{initials(track)}</span>
            </div>
            <div className="now-text">
              <div className="now-title">{displayTitle(track)}</div>
              <div className="muted small">{track.artist}</div>
            </div>
          </>
        ) : (
          <div className="muted small">Double-click a track to play</div>
        )}
      </div>

      <div className="transport">
        <div className="buttons">
          <button onClick={onPrev} aria-label="Previous">⏮</button>
          <button className="play" onClick={toggle} aria-label={playing ? 'Pause' : 'Play'} disabled={!track}>
            {playing ? '❚❚' : '▶'}
          </button>
          <button onClick={onNext} aria-label="Next">⏭</button>
        </div>
        <div className="seek">
          <span className="num small">{duration(time) || '0:00'}</span>
          <input
            type="range"
            min={0}
            max={dur || 0}
            step={0.1}
            value={time}
            disabled={!track}
            onChange={(e) => {
              if (audio.current) audio.current.currentTime = Number(e.target.value)
            }}
            style={{ ['--pct' as string]: `${dur ? (time / dur) * 100 : 0}%` }}
          />
          <span className="num small">{duration(dur) || '0:00'}</span>
        </div>
      </div>

      <div className="volume">
        <span>🔈</span>
        <input
          type="range"
          min={0}
          max={1}
          step={0.01}
          value={volume}
          onChange={(e) => setVolume(Number(e.target.value))}
          style={{ ['--pct' as string]: `${volume * 100}%` }}
        />
      </div>
    </footer>
  )
}

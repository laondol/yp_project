import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import type { CSSProperties, ImgHTMLAttributes, ReactNode } from 'react'

type LightboxState = { src: string; alt: string } | null
type LightboxContextValue = { openImage: (src: string, alt?: string) => void }

const LightboxContext = createContext<LightboxContextValue | null>(null)

export function useImageLightbox() {
  const ctx = useContext(LightboxContext)
  if (!ctx) throw new Error('ImageLightboxProvider is missing')
  return ctx
}

function isAttachmentImageSrc(src: string): boolean {
  if (!src) return false
  if (src.startsWith('data:image/') || src.startsWith('blob:')) return true
  try {
    const u = new URL(src, window.location.origin)
    return u.pathname.startsWith('/static/uploads/') ||
      u.pathname.startsWith('/uploads/') ||
      u.pathname.startsWith('/files/')
  } catch {
    return false
  }
}

export function ImageLightboxProvider({ children }: { children: ReactNode }) {
  const [image, setImage] = useState<LightboxState>(null)

  const openImage = useCallback((src: string, alt = '') => {
    if (!src) return
    setImage({ src, alt })
  }, [])

  const close = useCallback(() => setImage(null), [])

  useEffect(() => {
    // 함께사는양평 전역: 업로드 첨부 이미지는 클릭 시 확대, 우클릭 시 브라우저 기본 이미지 저장 유지
    const onClickCapture = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null
      if (!target || target.tagName !== 'IMG') return
      const img = target as HTMLImageElement
      if (img.closest('[data-no-lightbox], [contenteditable="true"], .cropper-container, .cropper-modal, .leaflet-container')) return
      const src = img.currentSrc || img.src
      if (!isAttachmentImageSrc(src)) return
      e.preventDefault()
      e.stopPropagation()
      openImage(src, img.alt || '')
    }
    document.addEventListener('click', onClickCapture, true)
    return () => document.removeEventListener('click', onClickCapture, true)
  }, [openImage])

  useEffect(() => {
    if (!image) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') close()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [image, close])

  return (
    <LightboxContext.Provider value={{ openImage }}>
      {children}
      {image && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="이미지 크게 보기"
          onClick={close}
          style={{
            position: 'fixed',
            inset: 0,
            zIndex: 10000,
            background: 'rgba(0,0,0,0.88)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '48px 12px 16px',
            cursor: 'zoom-out',
          }}
        >
          <button
            type="button"
            aria-label="닫기"
            onClick={(e) => { e.stopPropagation(); close() }}
            style={{
              position: 'fixed',
              top: '10px',
              right: '12px',
              width: '44px',
              height: '44px',
              borderRadius: '50%',
              border: '1px solid rgba(255,255,255,0.55)',
              background: 'rgba(0,0,0,0.55)',
              color: '#fff',
              fontSize: '24px',
              lineHeight: 1,
              cursor: 'pointer',
              zIndex: 10001,
            }}
          >
            ×
          </button>
          <img
            src={image.src}
            alt={image.alt}
            onClick={(e) => e.stopPropagation()}
            style={{
              maxWidth: '96vw',
              maxHeight: '90vh',
              width: 'auto',
              height: 'auto',
              objectFit: 'contain',
              background: '#fff',
              borderRadius: '6px',
              boxShadow: '0 12px 40px rgba(0,0,0,0.55)',
              cursor: 'default',
            }}
          />
        </div>
      )}
    </LightboxContext.Provider>
  )
}

type ZoomableImageProps = Omit<ImgHTMLAttributes<HTMLImageElement>, 'src' | 'onClick'> & {
  src: string
  alt?: string
  onClick?: ImgHTMLAttributes<HTMLImageElement>['onClick']
}

export function ZoomableImage({ src, alt = '', style, onClick, ...rest }: ZoomableImageProps) {
  const { openImage } = useImageLightbox()
  if (!src) return null
  const mergedStyle: CSSProperties = { cursor: 'zoom-in', ...style }
  return (
    <img
      {...rest}
      src={src}
      alt={alt}
      style={mergedStyle}
      onClick={(e) => {
        e.preventDefault()
        e.stopPropagation()
        onClick?.(e)
        openImage(src, alt)
      }}
    />
  )
}

export function RichContent({
  html,
  className,
  style,
}: {
  html: string
  className?: string
  style?: CSSProperties
}) {
  const { openImage } = useImageLightbox()
  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    const target = e.target as HTMLElement | null
    if (target && target.tagName === 'IMG') {
      const img = target as HTMLImageElement
      e.preventDefault()
      e.stopPropagation()
      openImage(img.currentSrc || img.src, img.alt || '')
    }
  }
  return (
    <div
      className={className ? `joguk-rich-content ${className}` : 'joguk-rich-content'}
      style={style}
      onClick={handleClick}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  )
}

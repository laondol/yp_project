import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import ContentEditor, { type ContentEditorHandle } from '../components/contentEditor/ContentEditor'
import { useAuth } from '../contexts/AuthContext'
import { canManagePage } from '../lib/adminAccess'

interface PostData {
  id: number
  title: string
  content: string
  user_id: number
  file_path?: string | null
}

export default function PostEditPage() {
  const { postId } = useParams()
  const navigate = useNavigate()
  const { user, loading: authLoading } = useAuth()
  const editorRef = useRef<ContentEditorHandle>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const [post, setPost] = useState<PostData | null>(null)
  const [title, setTitle] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!postId) return
    fetch(`/api/post/${postId}`, { credentials: 'include' })
      .then(r => (r.ok ? r.json() : Promise.reject(r.status)))
      .then(d => {
        setPost(d)
        setTitle(d.title || '')
        setLoading(false)
      })
      .catch(() => {
        setError('글을 불러올 수 없습니다.')
        setLoading(false)
      })
  }, [postId])

  const canEdit = !!post && !!user && (
    post.user_id === user.id || canManagePage(user, ['admin_proposals'])
  )

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!postId || submitting) return
    const content = editorRef.current?.getContent()?.trim() || ''
    if (!title.trim() || !content || content === '<br>') {
      alert('제목과 내용을 입력해 주세요.')
      return
    }
    setSubmitting(true)
    const fd = new FormData()
    fd.append('title', title.trim())
    fd.append('content', content)
    const loc = editorRef.current?.getLocation() || { lat: '', lng: '', addr: '' }
    if (loc.lat) fd.append('latitude', loc.lat)
    if (loc.lng) fd.append('longitude', loc.lng)
    if (loc.addr.trim()) fd.append('address', loc.addr.trim())
    const drawing = editorRef.current?.getDrawingData()
    if (drawing && drawing.length > 2000) fd.append('drawing_data', drawing)
    const file = fileRef.current?.files?.[0]
    if (file) fd.append('file', file)

    try {
      const res = await fetch(`/post/edit/${postId}`, {
        method: 'POST', body: fd, credentials: 'include',
      })
      if (res.ok) {
        alert('수정되었습니다.')
        navigate('/all-proposals')
        return
      }
      alert('저장하지 못했습니다. 권한을 확인해 주세요.')
    } catch {
      alert('서버 연결에 실패했습니다.')
    } finally {
      setSubmitting(false)
    }
  }

  if (loading || authLoading) {
    return <div className="text-center py-5"><div className="spinner-border" /></div>
  }
  if (error || !post) {
    return <div className="container mt-4"><div className="alert alert-danger mb-0">{error || '글을 찾을 수 없습니다.'}</div></div>
  }
  if (!canEdit) {
    return <div className="container mt-4"><div className="alert alert-danger mb-0">수정 권한이 없습니다.</div></div>
  }

  return (
    <div className="container mt-4" style={{ maxWidth: 900 }}>
      <h4 className="fw-bold mb-3">✏️ 제안 보완하기</h4>
      <form onSubmit={handleSubmit}>
        <div className="mb-3">
          <label className="form-label small fw-bold">제안 제목</label>
          <input
            type="text" className="form-control" value={title}
            onChange={e => setTitle(e.target.value)} required
          />
        </div>

        <div className="mb-3">
          <label className="form-label small fw-bold">보완할 내용</label>
          <ContentEditor
            ref={editorRef}
            initialContent={post.content || ''}
            placeholder="내용을 보완해 주세요."
          />
        </div>

        {post.file_path && (
          <div className="mb-3 p-3 bg-light rounded">
            <div className="small fw-bold mb-2">현재 첨부 자료</div>
            <img src={post.file_path} alt="첨부파일" className="img-fluid rounded" style={{ maxHeight: 200 }} />
            <div className="small text-muted mt-2">새 파일을 올리면 교체됩니다.</div>
          </div>
        )}

        <div className="mb-3">
          <label className="form-label small fw-bold">📎 참고 파일 변경 (선택)</label>
          <input ref={fileRef} type="file" className="form-control" accept="image/*,.pdf" />
        </div>

        <div className="d-flex gap-2">
          <button type="button" className="btn btn-light w-50" onClick={() => navigate('/all-proposals')}>취소</button>
          <button type="submit" className="btn btn-success w-50 fw-bold" disabled={submitting}>
            {submitting ? '저장 중…' : '보완 완료 및 제출'}
          </button>
        </div>
      </form>
    </div>
  )
}

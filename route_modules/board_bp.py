from flask import Blueprint, render_template, request, redirect, url_for, jsonify, session, current_app, send_file
from models import db, Post, Comment, User, Message, PointHistory, ShareReport, NewsArticle, PostVote, YardPost
from services.security import save_village_file
from services.ai_service import call_ai_judge
import base64, os
from datetime import datetime, timezone
from route_modules.common import author_email_for as _author_email, is_privileged_viewer, mask_name, mask_title, mask_post_item, is_ramp_post, masked_email, display_author, has_page_access

board_bp = Blueprint('board', __name__)

def _apply_post_location(post):
    """form의 latitude/longitude/address를 Post에 반영 (기존 값은 유지)"""
    lat = request.form.get('latitude')
    lng = request.form.get('longitude')
    addr = request.form.get('address', '').strip()
    try:
        if lat:
            post.latitude = float(lat)
        if lng:
            post.longitude = float(lng)
    except (TypeError, ValueError):
        pass
    if addr:
        post.address = addr

@board_bp.route('/api/board/upload-image', methods=['POST'])
def upload_post_image():
    """꿈꾸기 에디터 이미지 업로드. 업로드된 파일 URL을 반환해 에디터에 <img>로 삽입된다."""
    if 'user_id' not in session:
        return jsonify({"status": "error", "msg": "로그인이 필요합니다."}), 401
    from services.security import secure_save
    post_img_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], 'post_images')
    if not os.path.exists(post_img_dir):
        os.makedirs(post_img_dir)
    file = request.files.get('file')
    if not file:
        return jsonify({"status": "error", "msg": "파일이 없습니다."}), 400
    path = secure_save(file, post_img_dir)
    if not path:
        return jsonify({"status": "error", "msg": "업로드 할 수 없는 파일입니다."}), 400
    # FTP 백업 (이중저장)
    try:
        from services.security import ftp_backup
        import os as _os
        _abs = _os.path.join(current_app.root_path, path.lstrip('/'))
        ftp_backup(_abs, 'post_images')
    except Exception:
        pass
    return jsonify({"status": "success", "url": path})

def _serve_spa():
    import os
    from flask import current_app, send_file
    path = os.path.join(current_app.root_path, 'frontend', 'dist', 'index.html')
    if os.path.exists(path):
        return send_file(path)
    from flask import render_template
    return render_template('intro.html')

@board_bp.route('/post/<int:post_id>')
def view(post_id):
    post = Post.query.get_or_404(post_id)
    uid = session.get('user_id')
    role = session.get('role')
    is_owner = (post.user_id == uid)
    # AI 검토전: 작성자와 관리자만 접근
    if post.ai_score == 0 and post.created_at and post.created_at > datetime.now() - timedelta(hours=48):
        if not is_owner and role not in ('admin', 'leader'):
            return "검토전입니다. AI 분석 완료 후 공개됩니다.", 403
    # 낙제(-50점 이하): 작성자와 관리자만 접근
    if post.total_score <= -50:
        if not is_owner and role not in ('admin', 'leader'):
            return "접근 권한이 없습니다. 낙제(-50점 이하) 게시물은 작성자만 볼 수 있습니다.", 403
    comments = Comment.query.filter_by(post_id=post_id).order_by(Comment.created_at.asc()).all()
    return _serve_spa()

@board_bp.route('/submit', methods=['POST'])
def submit_post():
    if 'user_id' not in session:
        return jsonify({"status": "fail", "msg": "로그인이 필요합니다."}), 401
    title = request.form.get('title', '').strip()
    content = request.form.get('content', '').strip()
    if not title or not content:
        return jsonify({"status": "fail", "msg": "제목과 내용을 모두 입력해주세요."})
    user = User.query.get(session['user_id'])
    post = Post(title=title, content=content, user_id=user.id, author_name=user.email or user.username)
    _apply_post_location(post)
    if 'file' in request.files:
        file = request.files['file']
        if file and file.filename != '':
            file_url = save_village_file(file, current_app.config['UPLOAD_FOLDER'], post.author_name, user.town or 'unknown')
            post.file_path = file_url
            # FTP 백업 (이중저장)
            try:
                from services.security import ftp_backup
                _abs = os.path.join(current_app.root_path, file_url.lstrip('/'))
                ftp_backup(_abs, 'post_images')
            except Exception:
                pass
    drawing = request.form.get('drawing_data')
    if drawing and len(drawing) > 2000:
        data = base64.b64decode(drawing.split(",")[1])
        fname = f"draw_{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
        target_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], f"{post.author_name}_{user.town or 'unknown'}")
        if not os.path.exists(target_dir): os.makedirs(target_dir)
        draw_path = os.path.join(target_dir, fname)
        with open(draw_path, "wb") as f: f.write(data)
        post.file_path = f"/static/uploads/{post.author_name}_{user.town or 'unknown'}/{fname}"
        # FTP 백업 (이중저장)
        try:
            from services.security import ftp_backup
            ftp_backup(draw_path, 'post_images')
        except Exception:
            pass
    db.session.add(post)
    db.session.commit()
    ai_res = call_ai_judge(post.title, post.content)
    post.ai_score = ai_res.get('score', 0)
    post.recalc_total()
    post.ai_summary = ai_res.get('summary')
    post.ai_reason = ai_res.get('reason')
    post.ai_improvement_tip = ai_res.get('improvement_tip')
    db.session.commit()
    return jsonify({"status": "success", "id": post.id})

# --- [주민 전용] 제안 보완 수정 및 48시간 리셋 ---
@board_bp.route('/post/edit/<int:post_id>', methods=['GET', 'POST'])
def edit_post(post_id):
    if 'user_id' not in session: return "로그인 필요", 403
    post = Post.query.get_or_404(post_id)
    can_manage = (has_page_access('admin_proposals') or has_page_access('all_proposals')
                  or has_page_access('proposals'))
    if post.user_id != session['user_id'] and not can_manage:
        return "권한 없음", 403

    if request.method == 'GET':
        return _serve_spa()

    if request.method == 'POST':
        post.title = request.form['title']
        post.content = request.form['content']
        post.updated_at = datetime.now()
        post.is_forced_approved = False
        _apply_post_location(post) 
        
        # 파일 업로드 처리
        if 'file' in request.files:
            file = request.files['file']
            if file and file.filename != '':
                file_url = save_village_file(file, current_app.config['UPLOAD_FOLDER'], post.author_name, post.user.town if post.user else 'unknown')
                post.file_path = file_url
                # FTP 백업 (이중저장)
                try:
                    from services.security import ftp_backup
                    _abs = os.path.join(current_app.root_path, file_url.lstrip('/'))
                    ftp_backup(_abs, 'post_images')
                except Exception:
                    pass
        
        # 그림판 드로잉 저장
        drawing = request.form.get('drawing_data')
        if drawing and len(drawing) > 2000:
            data = base64.b64decode(drawing.split(",")[1])
            fname = f"draw_{datetime.now().strftime('%Y%m%d%H%M%S')}.png"
            target_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], f"{post.author_name}_{post.user.town if post.user else 'unknown'}")
            if not os.path.exists(target_dir): os.makedirs(target_dir)
            with open(os.path.join(target_dir, fname), "wb") as f: f.write(data)
            post.file_path = f"/static/uploads/{post.author_name}_{post.user.town if post.user else 'unknown'}/{fname}"
        
        ai_res = call_ai_judge(post.title, post.content)
        post.ai_score = ai_res.get('score', 0)
        post.recalc_total()
        post.ai_summary = ai_res.get('summary')
        post.ai_reason = ai_res.get('reason')
        post.ai_improvement_tip = ai_res.get('improvement_tip')
        
        db.session.commit()
        return redirect(url_for('all_proposals'))

@board_bp.route('/comment/<int:post_id>', methods=['POST'])
def add_comment(post_id):
    content = request.form.get('content')
    ai_res = call_ai_judge("", content, is_comment=True)
    new_cm = Comment(post_id=post_id, author=session.get('username', '이웃'), content=content, total_score=ai_res.get('score', 0))
    db.session.add(new_cm)
    db.session.commit()
    return redirect(url_for('.view', post_id=post_id))

# ============================================================
# [관리자 전용] AI 뉴스 큐레이션 시스템
# ============================================================

@board_bp.route('/post/like/<int:post_id>', methods=['POST'])
def post_like(post_id):
    uid = session.get('user_id')
    if not uid: return jsonify({'status':'error','msg':'로그인 필요'}), 401
    post = Post.query.get_or_404(post_id)
    existing = PostVote.query.filter_by(post_id=post_id, user_id=uid, vote_type='like').first()
    if existing:
        return jsonify({'status':'error','msg':'이미 좋아요 하셨습니다'}), 400
    v = PostVote(post_id=post_id, user_id=uid, vote_type='like')
    db.session.add(v)
    post.like_count = (post.like_count or 0) + 1
    db.session.commit()
    return jsonify({'status':'success', 'likes':post.like_count, 'dislikes':post.dislike_count or 0})

@board_bp.route('/post/dislike/<int:post_id>', methods=['POST'])
def post_dislike(post_id):
    uid = session.get('user_id')
    if not uid: return jsonify({'status':'error','msg':'로그인 필요'}), 401
    post = Post.query.get_or_404(post_id)
    existing = PostVote.query.filter_by(post_id=post_id, user_id=uid, vote_type='dislike').first()
    if existing:
        return jsonify({'status':'error','msg':'이미 별로예요 하셨습니다'}), 400
    v = PostVote(post_id=post_id, user_id=uid, vote_type='dislike')
    db.session.add(v)
    post.dislike_count = (post.dislike_count or 0) + 1
    db.session.commit()
    return jsonify({'status':'success', 'likes':post.like_count or 0, 'dislikes':post.dislike_count})

@board_bp.route('/post/agree/<int:post_id>', methods=['POST'])
def post_agree(post_id):
    uid = session.get('user_id')
    if not uid: return jsonify({'status':'error','msg':'로그인 필요'}), 401
    post = Post.query.get_or_404(post_id)
    existing = PostVote.query.filter_by(post_id=post_id, user_id=uid, vote_type='agree').first()
    if existing:
        return jsonify({'status':'error','msg':'이미 동의하셨습니다'}), 400
    voter = User.query.get(uid)
    cost = 10
    if (voter.points or 0) < cost:
        return jsonify({'status':'error','msg':f'립이 부족합니다. 필요: {cost}坭'}), 400
    voter.points = (voter.points or 0) - cost
    db.session.add(PointHistory(user_id=uid, change_type='agree', amount=-cost, balance_after=voter.points, description='제안 동의', related_id=post_id))
    v = PostVote(post_id=post_id, user_id=uid, vote_type='agree')
    db.session.add(v)
    agree_count = PostVote.query.filter_by(post_id=post_id, vote_type='agree').count()
    post.member_score = agree_count
    post.recalc_total()
    db.session.commit()
    return jsonify({'status': 'success', 'agree_count': agree_count, 'member_score': post.member_score, 'total_score': post.total_score, 'cost': cost, 'remaining': voter.points})

@board_bp.route('/post/agree-cancel/<int:post_id>', methods=['POST'])
def post_agree_cancel(post_id):
    uid = session.get('user_id')
    if not uid: return jsonify({'status':'error','msg':'로그인 필요'}), 401
    existing = PostVote.query.filter_by(post_id=post_id, user_id=uid, vote_type='agree').first()
    if not existing:
        return jsonify({'status':'error','msg':'동의 기록이 없습니다'}), 400
    db.session.delete(existing)
    post = Post.query.get_or_404(post_id)
    agree_count = PostVote.query.filter_by(post_id=post_id, vote_type='agree').count()
    post.member_score = agree_count
    post.recalc_total()
    db.session.commit()
    return jsonify({'status':'success', 'agree_count': agree_count, 'member_score': post.member_score, 'total_score': post.total_score})

# --- API endpoints ---

@board_bp.route('/api/posts')
def api_posts():
    category = request.args.get('category', '')
    status_filter = request.args.get('status', '')
    page = request.args.get('page', 1, type=int)
    q = Post.query
    if category: q = q.filter(Post.category == category)
    if status_filter: q = q.filter(Post.status == status_filter)
    posts = q.order_by(Post.created_at.desc()).paginate(page=page, per_page=21, error_out=False)
    items = []
    for p in posts.items:
        item = {
            'id': p.id, 'title': p.title, 'author_name': display_author(p.user_id, p.author_name),
            'author_email': _author_email(p.user_id),
            'category': p.category, 'status': p.status,
            'ai_score': p.ai_score, 'total_score': p.total_score,
            'like_count': p.like_count, 'dislike_count': p.dislike_count,
            'ai_summary': p.ai_summary,
            'created_at': p.created_at.isoformat() if p.created_at else None,
        }
        if is_ramp_post(p):
            item = mask_post_item(item, author_uid=p.user_id, page_key='ramp')
        items.append(item)
    return jsonify(items)

@board_bp.route('/api/board/post/<int:post_id>')
def api_board_post(post_id):
    post = Post.query.get_or_404(post_id)
    uid = session.get('user_id')
    role = session.get('role')
    comments = Comment.query.filter_by(post_id=post_id).order_by(Comment.created_at.asc()).all()
    if is_ramp_post(post) and not is_privileged_viewer(post.user_id, 'ramp'):
        return jsonify({
            'id': post.id, 'title': mask_title(post.title, keep=0.4), 'content': '',
            'author_name': display_author(post.user_id, post.author_name), 'user_id': post.user_id,
            'author_email': _author_email(post.user_id), 'category': post.category, 'status': post.status,
            'ai_score': post.ai_score, 'ai_summary': '', 'ai_reason': post.ai_reason,
            'admin_score': post.admin_score, 'leader_score': post.leader_score, 'member_score': post.member_score,
            'total_score': post.total_score, 'file_path': post.file_path,
            'latitude': post.latitude, 'longitude': post.longitude, 'address': post.address,
            'like_count': post.like_count, 'dislike_count': post.dislike_count,
            'is_finalized': post.is_finalized,
            'created_at': post.created_at.isoformat() if post.created_at else None,
            'updated_at': post.updated_at.isoformat() if post.updated_at else None,
            'can_view_content': False,
            'comments': [],
        })
    return jsonify({
        'post': {
            'id': post.id, 'title': post.title, 'content': post.content,
            'author_name': display_author(post.user_id, post.author_name), 'user_id': post.user_id,
            'author_email': _author_email(post.user_id),
            'file_path': post.file_path, 'category': post.category, 'status': post.status,
            'latitude': post.latitude, 'longitude': post.longitude, 'address': post.address,
            'ai_score': post.ai_score, 'ai_summary': post.ai_summary, 'ai_reason': post.ai_reason,
            'admin_score': post.admin_score, 'leader_score': post.leader_score,
            'member_score': post.member_score, 'total_score': post.total_score,
            'is_forced_approved': post.is_forced_approved,
            'like_count': post.like_count, 'dislike_count': post.dislike_count,
            'is_finalized': post.is_finalized,
            'created_at': post.created_at.isoformat() if post.created_at else None,
            'updated_at': post.updated_at.isoformat() if post.updated_at else None,
        },
        'comments': [{
            'id': c.id, 'author': c.author, 'content': c.content,
            'parent_id': c.parent_id, 'total_score': c.total_score,
            'author_email': _author_email(c.user_id),
            'created_at': c.created_at.isoformat() if c.created_at else None,
        } for c in comments],
        'is_owner': post.user_id == uid,
        'role': role,
    })

@board_bp.route('/api/board/search')
def api_board_search():
    q = request.args.get('q', '').strip()
    results = {'posts': [], 'shares': [], 'news': [], 'yard': []}
    if q:
        ramp_hits = Post.query.filter(db.or_(Post.title.ilike(f'%{q}%'), Post.content.ilike(f'%{q}%'))).order_by(Post.created_at.desc()).limit(20).all()
        results['posts'] = []
        for p in ramp_hits:
            item = {'id': p.id, 'title': p.title, 'content': (p.content or '')[:100], 'author_name': display_author(p.user_id, p.author_name), 'created_at': p.created_at.isoformat() if p.created_at else None}
            if is_ramp_post(p):
                item = mask_post_item(item, author_uid=p.user_id, page_key='ramp')
            results['posts'].append(item)
        results['shares'] = [{'id': s.id, 'title': s.title, 'description': (s.description or '')[:100], 'author_name': display_author(s.user_id, s.author_name), 'created_at': s.created_at.isoformat() if s.created_at else None} for s in ShareReport.query.filter(db.or_(ShareReport.title.ilike(f'%{q}%'), ShareReport.description.ilike(f'%{q}%'))).order_by(ShareReport.created_at.desc()).limit(20).all()]
        results['news'] = [{'id': n.id, 'title': n.title, 'summary': (n.summary or '')[:100], 'created_at': n.created_at.isoformat() if n.created_at else None} for n in NewsArticle.query.filter(db.or_(NewsArticle.title.ilike(f'%{q}%'), NewsArticle.summary.ilike(f'%{q}%'), NewsArticle.content.ilike(f'%{q}%')), db.or_(NewsArticle.is_selected == True, NewsArticle.world_admin_approved == True, NewsArticle.kr_yp_admin_approved == True)).order_by(NewsArticle.created_at.desc()).limit(20).all()]
        results['yard'] = [{'id': y.id, 'title': y.title, 'content': (y.content or '')[:100], 'author_name': y.author_name or '', 'created_at': y.created_at.isoformat() if y.created_at else None} for y in YardPost.query.filter(YardPost.is_active == True, YardPost.is_approved == True, db.or_(YardPost.title.ilike(f'%{q}%'), YardPost.content.ilike(f'%{q}%'))).order_by(YardPost.created_at.desc()).limit(20).all()]
        return jsonify(results)
    return jsonify(results)

@board_bp.route('/api/post/<int:post_id>')
def api_post_detail(post_id):
    post = Post.query.get_or_404(post_id)
    if is_ramp_post(post) and not is_privileged_viewer(post.user_id, 'ramp'):
        return jsonify({
            'id': post.id, 'title': mask_title(post.title, keep=0.4), 'content': '',
            'author_name': display_author(post.user_id, post.author_name), 'user_id': post.user_id,
            'author_email': _author_email(post.user_id), 'category': post.category, 'status': post.status,
            'ai_score': post.ai_score, 'ai_summary': '', 'ai_reason': post.ai_reason,
            'admin_score': post.admin_score, 'leader_score': post.leader_score, 'member_score': post.member_score,
            'total_score': post.total_score, 'file_path': post.file_path,
            'latitude': post.latitude, 'longitude': post.longitude, 'address': post.address,
            'like_count': post.like_count, 'dislike_count': post.dislike_count,
            'user_vote': None,
            'created_at': post.created_at.isoformat() if post.created_at else None,
            'comments': [],
            'can_view_content': False,
        })
    uid = session.get('user_id')
    user_vote = None
    if uid:
        from models import PostVote
        v = PostVote.query.filter_by(post_id=post_id, user_id=uid).first()
        if v: user_vote = v.vote_type
    comments = Comment.query.filter_by(post_id=post_id).order_by(Comment.created_at.asc()).all()
    return jsonify({
        'id': post.id, 'title': post.title, 'content': post.content,
        'author_name': display_author(post.user_id, post.author_name), 'user_id': post.user_id,
        'author_email': _author_email(post.user_id),
        'category': post.category, 'status': post.status,
        'ai_score': post.ai_score, 'ai_summary': post.ai_summary, 'ai_reason': post.ai_reason,
        'admin_score': post.admin_score, 'leader_score': post.leader_score, 'member_score': post.member_score,
        'total_score': post.total_score, 'file_path': post.file_path,
        'latitude': post.latitude, 'longitude': post.longitude, 'address': post.address,
        'like_count': post.like_count, 'dislike_count': post.dislike_count,
        'user_vote': user_vote,
        'created_at': post.created_at.isoformat() if post.created_at else None,
        'comments': [{
            'id': c.id, 'author': c.author, 'content': c.content,
            'total_score': c.total_score, 'parent_id': c.parent_id,
            'author_email': _author_email(c.user_id),
            'created_at': c.created_at.isoformat() if c.created_at else None,
        } for c in comments],
    })



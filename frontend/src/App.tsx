import { useState } from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { AuthProvider, useAuth } from './contexts/AuthContext'
import NavBar from './components/NavBar'
import ProtectedRoute from './components/ProtectedRoute'
import LegalLayout from './components/LegalLayout'
import RoleRoute from './components/RoleRoute'
import ShareList from './pages/ShareList'
import ShareDetail from './pages/ShareDetail'
import ShareReport from './pages/ShareReport'
import ShareEdit from './pages/ShareEdit'
import { ImageLightboxProvider } from './components/ImageLightbox'

function HomeRoute() {
  const { user, introEnabled, loading } = useAuth()
  if (loading) return null
  // 홈을 회원정보페이지로 지정한 경우, 루트 접속 시 회원정보로 이동
  if (user && introEnabled) return <Navigate to={`/user/${user.id}`} replace />
  return <IntroPage />
}

import EpubList from './pages/EpubList'
import EpubEditor from './pages/EpubEditor'
import GuideList from './pages/GuideList'
import GuideTemplates from './pages/GuideTemplates'
import NewsList from './pages/NewsList'
import NewsDetail from './pages/NewsDetail'
import LegalList from './pages/LegalList'
import LegalDetail from './pages/LegalDetail'
import LegalWrite from './pages/LegalWrite'
import LegalSchedule from './pages/LegalSchedule'
import LegalAppointmentEditPage from './pages/LegalAppointmentEditPage'
import PsychoList from './pages/PsychoList'
import PsychoDetail from './pages/PsychoDetail'
import PsychoWrite from './pages/PsychoWrite'
import PsychoSchedule from './pages/PsychoSchedule'
import PublicBikeGuidePage from './pages/PublicBikeGuidePage'
import VillagePage from './pages/VillagePage'
import VillageEventList from './pages/VillageEventList'
import VillageEventDetail from './pages/VillageEventDetail'
import VillageMyWishes from './pages/VillageMyWishes'
import FriendsList from './pages/FriendsList'
import FriendsMap from './pages/FriendsMap'
import MessageInbox from './pages/MessageInbox'
import MessageSend from './pages/MessageSend'
import DiscussionListPage from './pages/DiscussionListPage'
import DiscussionRoomPage from './pages/DiscussionRoomPage'
import ConstructionPage from './pages/ConstructionPage'
import HeritageDetailPage from './pages/HeritageDetailPage'
import SchedulePage from './pages/SchedulePage'
import AdminDashboard from './pages/AdminDashboard'
import AdminUsagePage from './pages/AdminUsagePage'
import AdminUsers from './pages/AdminUsers'
import AdminNews from './pages/AdminNews'
import YardPage from './pages/YardPage'
import YardDetail from './pages/YardDetail'
import YardEditPage from './pages/YardEditPage'
import AdminYard from './pages/AdminYard'
import AdminShareReports from './pages/AdminShareReports'
import AdminStores from './pages/AdminStores'
import AdminStoreReviews from './pages/AdminStoreReviews'
import AdminAlerts from './pages/AdminAlerts'
import AdminConstructionNotices from './pages/AdminConstructionNotices'
import AdminAiChat from './pages/AdminAiChat'
import AdminAiTrain from './pages/AdminAiTrain'
import AdminAiBroadcasts from './pages/AdminAiBroadcasts'
import AdminPendingLetters from './pages/AdminPendingLetters'
import AdminPageManagers from './pages/AdminPageManagers'
import AdminMessage from './pages/AdminMessage'
import AdminPostgresql from './pages/AdminPostgresql'
import AdminRampApplications from './pages/AdminRampApplications'
import AdminPostDetail from './pages/AdminPostDetail'
import IntroPage from './pages/IntroPage'
import WidgetDemoPage from './pages/WidgetDemoPage'
import NoteListPage from './pages/NoteListPage'
import NoteWritePage from './pages/NoteWritePage'
import NotePublicPage from './pages/NotePublicPage'
import NoteDetailPage from './pages/NoteDetailPage'
import PresentationPage from './pages/PresentationPage'
import ProposalPage from './pages/ProposalPage'
import AllProposalsPage from './pages/AllProposalsPage'
import TermsPage from './pages/TermsPage'
import CharterPage from './pages/CharterPage'
import MainPage from './pages/MainPage'
import LoginPage from './pages/LoginPage'
import RegisterPage from './pages/RegisterPage'
import ResetPasswordPage from './pages/ResetPasswordPage'
import ResetConfirmPage from './pages/ResetConfirmPage'
import ServiceLegalPage from './pages/ServiceLegalPage'
import ServiceLegalEditPage from './pages/ServiceLegalEditPage'
import ServicePsychoPage from './pages/ServicePsychoPage'
import ServicePsychoEditPage from './pages/ServicePsychoEditPage'
import ServiceRampPage from './pages/ServiceRampPage'
import StoreDetailPage from './pages/StoreDetailPage'
import AiChatPage from './pages/AiChatPage'
import ChatPage from './pages/ChatPage'
import TongBotChatPage from './pages/TongBotChatPage'
import ViewPage from './pages/ViewPage'
import PostEditPage from './pages/PostEditPage'
import SearchPage from './pages/SearchPage'
import LegalIssuesPage from './pages/LegalIssuesPage'
import LegalIssueWritePage from './pages/LegalIssueWritePage'
import LegalIssueDetailPage from './pages/LegalIssueDetailPage'
import LegalIssuesAdminPage from './pages/LegalIssuesAdminPage'
import LeaderShareReportsPage from './pages/LeaderShareReportsPage'
import ShareMapPage from './pages/ShareMapPage'


import PsychoAdminPage from './pages/PsychoAdminPage'
import PsychoAdminAppointmentsPage from './pages/PsychoAdminAppointmentsPage'
import UserProfilePage from './pages/UserProfilePage'
import EditProfilePage from './pages/EditProfilePage'
import SchedulePopupPage from './pages/SchedulePopupPage'
import MemoPage from './pages/MemoPage'
import VillageAdminPage from './pages/VillageAdminPage'
import VillageQrPage from './pages/VillageQrPage'
import VillageQrDisplay from './pages/VillageQrDisplay'
import VillageQrApprovals from './pages/VillageQrApprovals'
import VillageEventCreatePage from './pages/VillageEventCreatePage'
import VillageEventQrPage from './pages/VillageEventQrPage'
import VillageJinConsentPage from './pages/VillageJinConsentPage'
import VillageJoinPage from './pages/VillageJoinPage'
import NewsTabsPage from './pages/NewsTabsPage'
import MyDID from './pages/MyDID'
import AdminIssueVC from './pages/AdminIssueVC'
import DIDClaimPage from './pages/DIDClaimPage'
import AdminNewsEdit from './pages/AdminNewsEdit'
import AdminNewsRecommendations from './pages/AdminNewsRecommendations'
import AdminStoreEdit from './pages/AdminStoreEdit'
import AdminAlertEdit from './pages/AdminAlertEdit'
import VillagePageEdit from './pages/VillagePageEdit'
import VillagePageView from './pages/VillagePageView'
import VillageMapAdminPage from './pages/VillageMapAdminPage'
import CompassNavPage from './pages/CompassNavPage'
import FloatingMemo from './components/FloatingMemo'
import PopupBar from './components/PopupBar'

function Footer() {
  const host = window.location.hostname
  const name = host === 'localhost' || host === '127.0.0.1' ? '함께사는로컬'
    : host === 'test.unocum.kr' ? '함께사는테스트' : '함께사는양평'
  const path = window.location.pathname
  const isLegalPage = path.startsWith('/legal') || path.startsWith('/service/legal')
  return (
    <footer className="text-center py-4 border-top" style={{ background: '#f8f9fa' }}>
      <div className="container">
        {isLegalPage ? (
          <span className="text-muted small">
            {name} : 이훈노무사법률사무소 : All Rights Reserved
          </span>
        ) : (
          <>
            <span className="fw-bold text-success">{name}</span>
            <span className="text-muted mx-2">|</span>
            <a href="mailto:admin@unocum.kr" className="text-muted text-decoration-none small">admin@unocum.kr</a>
          </>
        )}
      </div>
    </footer>
  )
}

function usePopup() {
  const [params] = useState(() => new URLSearchParams(window.location.search))
  return params.get('popup') === '1'
}

export default function App() {
  const isPopup = usePopup()
  return (
    <AuthProvider>
      <BrowserRouter>
        <ImageLightboxProvider>
        {isPopup && <PopupBar />}
        {!isPopup && <NavBar />}
        {!isPopup && <FloatingMemo />}
        <div className={isPopup ? '' : 'container pb-5'} style={isPopup ? { paddingTop: 5, paddingBottom: 5, paddingLeft: 10, paddingRight: 10 } : undefined}>
          <Routes>
            {/* Public: intro / auth / share (공유마당) */}
            <Route path="/" element={<HomeRoute />} />
            <Route path="/intro" element={<IntroPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route path="/reset-password/:token" element={<ResetConfirmPage />} />
            <Route path="/terms" element={<TermsPage />} />
            <Route path="/charter" element={<CharterPage />} />
            <Route path="/share" element={<ShareList />} />
            <Route path="/yard" element={<ProtectedRoute><YardPage /></ProtectedRoute>} />
            <Route path="/yard/:id" element={<ProtectedRoute><YardDetail /></ProtectedRoute>} />
            <Route path="/yard/edit" element={<ProtectedRoute><YardEditPage /></ProtectedRoute>} />
            <Route path="/admin/yard" element={<ProtectedRoute><AdminYard /></ProtectedRoute>} />
            <Route path="/share/detail/:id" element={<ShareDetail />} />
            <Route path="/share/report" element={<ShareReport />} />
            <Route path="/share/edit/:id" element={<ShareEdit />} />
            <Route path="/share/map" element={<ShareMapPage />} />
            <Route path="/leader/share-reports" element={<LeaderShareReportsPage />} />
            <Route path="/compass" element={<CompassNavPage />} />

            {/* Open to all (read-only): 소개 / 하는일 / 제안 */}
            <Route path="/presentation" element={<PresentationPage />} />
            <Route path="/proposal" element={<ProposalPage />} />
            <Route path="/all-proposals" element={<AllProposalsPage />} />
            <Route path="/main" element={<MainPage />} />
            <Route path="/service/legal" element={<LegalLayout><ServiceLegalPage /></LegalLayout>} />
            <Route path="/service/legal/edit" element={<ProtectedRoute><LegalLayout><ServiceLegalEditPage /></LegalLayout></ProtectedRoute>} />
            <Route path="/service/psycho" element={<ServicePsychoPage />} />
            <Route path="/service/psycho/edit" element={<ProtectedRoute><ServicePsychoEditPage /></ProtectedRoute>} />
            <Route path="/service/ramp" element={<ServiceRampPage />} />
            <Route path="/guide/public-bike" element={<PublicBikeGuidePage />} />

            {/* 위젯 에디터 */}
            <Route path="/widget-editor" element={<ProtectedRoute><WidgetDemoPage /></ProtectedRoute>} />

            {/* 통벗 노트 */}
            <Route path="/note" element={<ProtectedRoute><NoteListPage /></ProtectedRoute>} />
            <Route path="/note/new" element={<ProtectedRoute><NoteWritePage /></ProtectedRoute>} />
            <Route path="/note/public/:id" element={<NotePublicPage />} />
            <Route path="/note/:id" element={<ProtectedRoute><NoteDetailPage /></ProtectedRoute>} />
            <Route path="/note/:id/edit" element={<ProtectedRoute><NoteWritePage /></ProtectedRoute>} />

            {/* Protected: 관리자/마을지기 전용 */}
            <Route path="/ai/chat" element={<RoleRoute roles={['admin', 'leader']}><AiChatPage /></RoleRoute>} />
            <Route path="/chat" element={<ProtectedRoute><ChatPage /></ProtectedRoute>} />
            <Route path="/bot/chat" element={<ProtectedRoute><TongBotChatPage /></ProtectedRoute>} />
            <Route path="/post/edit/:postId" element={<ProtectedRoute><PostEditPage /></ProtectedRoute>} />
            <Route path="/post/:postId" element={<ProtectedRoute><ViewPage /></ProtectedRoute>} />
            <Route path="/search" element={<ProtectedRoute><SearchPage /></ProtectedRoute>} />
            <Route path="/epub" element={<ProtectedRoute><EpubList /></ProtectedRoute>} />
            <Route path="/epub/list" element={<ProtectedRoute><EpubList /></ProtectedRoute>} />
            <Route path="/epub/new" element={<ProtectedRoute><EpubList /></ProtectedRoute>} />
            <Route path="/epub/edit/:id" element={<ProtectedRoute><EpubEditor /></ProtectedRoute>} />
            <Route path="/guide" element={<ProtectedRoute><GuideList /></ProtectedRoute>} />
            <Route path="/guide/templates" element={<ProtectedRoute><GuideTemplates /></ProtectedRoute>} />
            <Route path="/user/:userId" element={<ProtectedRoute><UserProfilePage /></ProtectedRoute>} />
            <Route path="/user/edit-profile" element={<ProtectedRoute><EditProfilePage /></ProtectedRoute>} />
            <Route path="/user/:userId" element={<ProtectedRoute><UserProfilePage /></ProtectedRoute>} />            
            <Route path="/news" element={<NewsList />} />
            <Route path="/news/:id" element={<NewsDetail />} />
            <Route path="/world-news" element={<NewsTabsPage />} />
            <Route path="/yp-news" element={<NewsTabsPage />} />
            <Route path="/kr-yp-news" element={<NewsTabsPage />} />
            <Route path="/legal/issues/admin" element={<ProtectedRoute><LegalLayout><LegalIssuesAdminPage /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/issues/write" element={<ProtectedRoute><LegalLayout><LegalIssueWritePage /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/issues/:postId" element={<ProtectedRoute><LegalLayout><LegalIssueDetailPage /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/issues" element={<ProtectedRoute><LegalLayout><LegalIssuesPage /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/write" element={<ProtectedRoute><LegalLayout><LegalWrite /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/schedule" element={<ProtectedRoute><LegalLayout><LegalSchedule /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/edit/:id" element={<ProtectedRoute><LegalLayout><LegalWrite /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/:id" element={<ProtectedRoute><LegalLayout><LegalDetail /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal/appointment/edit/:id" element={<ProtectedRoute><LegalLayout><LegalAppointmentEditPage /></LegalLayout></ProtectedRoute>} />
            <Route path="/legal" element={<ProtectedRoute><LegalLayout><LegalList /></LegalLayout></ProtectedRoute>} />
            <Route path="/psycho/admin/appointments" element={<ProtectedRoute><PsychoAdminAppointmentsPage /></ProtectedRoute>} />
            <Route path="/psycho/admin" element={<ProtectedRoute><PsychoAdminPage /></ProtectedRoute>} />
            <Route path="/psycho" element={<ProtectedRoute><PsychoList /></ProtectedRoute>} />
            <Route path="/psycho/:id" element={<ProtectedRoute><PsychoDetail /></ProtectedRoute>} />
            <Route path="/psycho/:id/edit" element={<ProtectedRoute><PsychoWrite /></ProtectedRoute>} />
            <Route path="/psycho/write" element={<ProtectedRoute><PsychoWrite /></ProtectedRoute>} />
            <Route path="/psycho/schedule" element={<ProtectedRoute><PsychoSchedule /></ProtectedRoute>} />
            <Route path="/village/admin" element={<ProtectedRoute><VillageAdminPage /></ProtectedRoute>} />
            <Route path="/village/qr" element={<ProtectedRoute><VillageQrPage /></ProtectedRoute>} />
            <Route path="/village/qr-display" element={<ProtectedRoute><VillageQrDisplay /></ProtectedRoute>} />
            <Route path="/village/qr-approvals" element={<ProtectedRoute><VillageQrApprovals /></ProtectedRoute>} />
            <Route path="/village/event/create" element={<ProtectedRoute><VillageEventCreatePage /></ProtectedRoute>} />
            <Route path="/village/event/:eventId/qr" element={<ProtectedRoute><VillageEventQrPage /></ProtectedRoute>} />
            <Route path="/village/invite/:target" element={<ProtectedRoute><VillageJinConsentPage /></ProtectedRoute>} />
            <Route path="/village/join" element={<ProtectedRoute><VillageJoinPage /></ProtectedRoute>} />
            <Route path="/village" element={<ProtectedRoute><VillagePage /></ProtectedRoute>} />
            <Route path="/village/page" element={<ProtectedRoute><VillagePageEdit /></ProtectedRoute>} />
            <Route path="/village/view/:tmyeon/:tri" element={<ProtectedRoute><VillagePageView /></ProtectedRoute>} />
            <Route path="/village/map-admin" element={<ProtectedRoute><VillageMapAdminPage /></ProtectedRoute>} />
            <Route path="/village/events" element={<ProtectedRoute><VillageEventList /></ProtectedRoute>} />
            <Route path="/village/events/:id" element={<ProtectedRoute><VillageEventDetail /></ProtectedRoute>} />
            <Route path="/village/my-wishes" element={<ProtectedRoute><VillageMyWishes /></ProtectedRoute>} />
            <Route path="/friends" element={<ProtectedRoute><FriendsList /></ProtectedRoute>} />
            <Route path="/friends/map" element={<ProtectedRoute><FriendsMap /></ProtectedRoute>} />
            <Route path="/messages" element={<ProtectedRoute><MessageInbox /></ProtectedRoute>} />
            <Route path="/message/inbox" element={<ProtectedRoute><MessageInbox /></ProtectedRoute>} />
            <Route path="/message/send" element={<ProtectedRoute><MessageSend /></ProtectedRoute>} />
            <Route path="/message/send/global" element={<ProtectedRoute><MessageSend /></ProtectedRoute>} />
            <Route path="/message/send/admin" element={<ProtectedRoute><MessageSend /></ProtectedRoute>} />
            <Route path="/message/send/village_leader" element={<ProtectedRoute><MessageSend /></ProtectedRoute>} />
            <Route path="/discussion" element={<ProtectedRoute><DiscussionListPage /></ProtectedRoute>} />
            <Route path="/discussion/:id" element={<ProtectedRoute><DiscussionRoomPage /></ProtectedRoute>} />
            <Route path="/message/admin/pending" element={<ProtectedRoute><AdminPendingLetters /></ProtectedRoute>} />
            <Route path="/construction" element={<ConstructionPage />} />
            <Route path="/construction/place/:placeKey" element={<HeritageDetailPage />} />
            <Route path="/construction/store/:storeName" element={<StoreDetailPage />} />
            <Route path="/schedule" element={<ProtectedRoute><SchedulePage /></ProtectedRoute>} />
            <Route path="/memo" element={<ProtectedRoute><MemoPage /></ProtectedRoute>} />
            <Route path="/schedule2" element={<ProtectedRoute><SchedulePage /></ProtectedRoute>} />
            <Route path="/schedule-popup" element={<ProtectedRoute><SchedulePopupPage /></ProtectedRoute>} />
            <Route path="/my/did" element={<ProtectedRoute><MyDID /></ProtectedRoute>} />
            <Route path="/did/claim" element={<ProtectedRoute><DIDClaimPage /></ProtectedRoute>} />
            <Route path="/admin" element={<ProtectedRoute><AdminDashboard /></ProtectedRoute>} />
            <Route path="/admin/usage" element={<RoleRoute roles={['admin', 'leader']}><AdminUsagePage /></RoleRoute>} />
            <Route path="/admin/users" element={<ProtectedRoute><AdminUsers /></ProtectedRoute>} />
            <Route path="/admin/news" element={<ProtectedRoute><AdminNews /></ProtectedRoute>} />
            <Route path="/admin/news/create" element={<ProtectedRoute><AdminNewsEdit /></ProtectedRoute>} />
            <Route path="/admin/news/edit/:id" element={<ProtectedRoute><AdminNewsEdit /></ProtectedRoute>} />
            <Route path="/admin/labor-news/edit/:id" element={<ProtectedRoute><AdminNewsEdit type="labor" /></ProtectedRoute>} />
            <Route path="/admin/labor-news/create" element={<ProtectedRoute><AdminNewsEdit type="labor" /></ProtectedRoute>} />
            <Route path="/admin/news/recommendations" element={<ProtectedRoute><AdminNewsRecommendations /></ProtectedRoute>} />
            <Route path="/admin/share-reports" element={<ProtectedRoute><AdminShareReports /></ProtectedRoute>} />
            <Route path="/admin/stores" element={<ProtectedRoute><AdminStores /></ProtectedRoute>} />
            <Route path="/admin/store-reviews" element={<ProtectedRoute><AdminStoreReviews /></ProtectedRoute>} />
            <Route path="/admin/stores/new" element={<ProtectedRoute><AdminStoreEdit /></ProtectedRoute>} />
            <Route path="/admin/stores/edit/:id" element={<ProtectedRoute><AdminStoreEdit /></ProtectedRoute>} />
            <Route path="/admin/alerts" element={<ProtectedRoute><AdminAlerts /></ProtectedRoute>} />
            <Route path="/admin/alerts/new" element={<ProtectedRoute><AdminAlertEdit /></ProtectedRoute>} />
            <Route path="/admin/alerts/edit/:id" element={<ProtectedRoute><AdminAlertEdit /></ProtectedRoute>} />
            <Route path="/admin/construction-notices" element={<ProtectedRoute><AdminConstructionNotices /></ProtectedRoute>} />
            <Route path="/admin/ai-chat" element={<ProtectedRoute><AdminAiChat /></ProtectedRoute>} />
            <Route path="/admin/ai-train" element={<ProtectedRoute><AdminAiTrain /></ProtectedRoute>} />
            <Route path="/admin/ai-broadcasts" element={<ProtectedRoute><AdminAiBroadcasts /></ProtectedRoute>} />
            <Route path="/admin/pending-letters" element={<ProtectedRoute><AdminPendingLetters /></ProtectedRoute>} />
            <Route path="/admin/page-managers" element={<ProtectedRoute><AdminPageManagers /></ProtectedRoute>} />
            <Route path="/admin/message" element={<ProtectedRoute><AdminMessage /></ProtectedRoute>} />
            <Route path="/admin/postgresql" element={<ProtectedRoute><AdminPostgresql /></ProtectedRoute>} />
            <Route path="/admin/ramp-applications" element={<ProtectedRoute><AdminRampApplications /></ProtectedRoute>} />
            <Route path="/admin/post/:id" element={<ProtectedRoute><AdminPostDetail /></ProtectedRoute>} />
            <Route path="/admin/did/issue" element={<ProtectedRoute><AdminIssueVC /></ProtectedRoute>} />

            {/* Default */}
            <Route path="*" element={<IntroPage />} />
          </Routes>
        </div>
        {!isPopup && <Footer />}
        </ImageLightboxProvider>
      </BrowserRouter>
    </AuthProvider>
  )
}

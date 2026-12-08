import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth.jsx";
import Landing from "./pages/Landing.jsx";
import Login from "./pages/Login.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import EventManage from "./pages/EventManage.jsx";
import Guest from "./pages/Guest.jsx";

function RequireAuth({ children }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="center muted">Loading…</p>;
  if (!user) return <Navigate to="/organizer/login" replace />;
  return children;
}

function Header() {
  const { user, signOut } = useAuth();
  const { pathname } = useLocation();
  const isGuestPage = pathname.startsWith("/e/");
  return (
    <header className="topbar">
      <Link to="/" className="brand">
        <span className="brand-mark" aria-hidden="true">◐</span> Data Dive Snaps
      </Link>
      {!isGuestPage && (
        <nav>
          {user ? (
            <>
              <Link to="/organizer">My events</Link>
              <button className="link-button" onClick={signOut}>Sign out</button>
            </>
          ) : (
            <Link to="/organizer/login">Photographer sign in</Link>
          )}
        </nav>
      )}
    </header>
  );
}

export default function App() {
  return (
    <>
      <Header />
      <main className="page">
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/organizer/login" element={<Login />} />
          <Route path="/organizer" element={<RequireAuth><Dashboard /></RequireAuth>} />
          <Route path="/organizer/events/:id" element={<RequireAuth><EventManage /></RequireAuth>} />
          <Route path="/e/:token" element={<Guest />} />
          <Route path="*" element={<p className="center muted">Page not found. <Link to="/">Go home</Link></p>} />
        </Routes>
      </main>
      <footer className="footer">Built as a B.Tech project · Photos are only shown to people who hold the event link.</footer>
    </>
  );
}

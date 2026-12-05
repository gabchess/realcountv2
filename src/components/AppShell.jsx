import AppHeader from './AppHeader';

export default function AppShell({ children }) {
  return <><a className="skip-link" href="#main-content">Skip to content</a><AppHeader />
    <main id="main-content" className="container app-main" tabIndex="-1">{children}</main>
    <footer className="container app-footer"><p>Your follower list is stored privately to your account. Scoring is a heuristic, not a verdict.</p>
      <a href="https://github.com/gabchess/realcountv2" target="_blank" rel="noreferrer">Source and method</a>
    </footer></>;
}
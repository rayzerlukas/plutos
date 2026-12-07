import { Route, Routes } from "react-router";
import { Header } from "./components/Header";
import { Market } from "./pages/Market";
import { Overview } from "./pages/Overview";
import { Placeholder } from "./pages/Placeholder";
import { Position } from "./pages/Position";
import { Positions } from "./pages/Positions";
import { Reports } from "./pages/Reports";
import { Settings } from "./pages/Settings";
import { System } from "./pages/System";
import { Watched } from "./pages/Watched";

export function App() {
  return (
    <div className="app">
      <div className="page">
        <Header />
        <main>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/positions" element={<Positions />} />
            <Route path="/positions/:isin" element={<Position />} />
            <Route path="/watchlist/:isin" element={<Watched />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/reports/:isin" element={<Reports />} />
            <Route path="/market" element={<Market />} />
            <Route path="/system" element={<System />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Placeholder title="Page not found" />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

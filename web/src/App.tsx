import { Route, Routes } from "react-router";
import { Header } from "./components/Header";
import { Market } from "./pages/Market";
import { Overview } from "./pages/Overview";
import { Placeholder } from "./pages/Placeholder";
import { Position } from "./pages/Position";
import { Positions } from "./pages/Positions";
import { Settings } from "./pages/Settings";
import { System } from "./pages/System";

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
            {/* built in later steps of docs/build-plan.md */}
            <Route path="/reports/*" element={<Placeholder title="Reports" />} />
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

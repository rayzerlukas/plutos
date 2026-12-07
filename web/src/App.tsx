import { Route, Routes } from "react-router";
import { Header } from "./components/Header";
import { Overview } from "./pages/Overview";
import { Placeholder } from "./pages/Placeholder";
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
            {/* built in later steps of docs/build-plan.md */}
            <Route path="/positions/*" element={<Placeholder title="Positions" />} />
            <Route path="/reports/*" element={<Placeholder title="Reports" />} />
            <Route path="/market/*" element={<Placeholder title="Market" />} />
            <Route path="/system" element={<System />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Placeholder title="Page not found" />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

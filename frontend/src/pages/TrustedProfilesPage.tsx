import React, { useState } from "react";
import { Pencil, Plus, ShieldCheck, Trash2 } from "lucide-react";
import type { TrustedProfile, TrustedProfileCreate } from "../types/ghostscan";
import { api } from "../api/client";

interface TrustedProfilesPageProps {
  profiles: TrustedProfile[];
  onRefreshProfiles: () => Promise<void>;
}

const EMPTY_FORM = {
  name: "",
  ssid: "",
  bssidsText: "",
  authModesText: "WPA2_ENTERPRISE",
  officialPortalDomain: "",
  notes: "",
};

export const TrustedProfilesPage: React.FC<TrustedProfilesPageProps> = ({
  profiles,
  onRefreshProfiles,
}) => {
  const [editingId, setEditingId] = useState<number | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const resetForm = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setError(null);
  };

  const startEdit = (profile: TrustedProfile) => {
    setEditingId(profile.id);
    setForm({
      name: profile.name,
      ssid: profile.ssid,
      bssidsText: profile.expected_bssids.join(", "),
      authModesText: profile.expected_auth_modes.join(", "),
      officialPortalDomain: profile.official_portal_domain ?? "",
      notes: profile.notes,
    });
    setError(null);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const payload: TrustedProfileCreate = {
      name: form.name.trim(),
      ssid: form.ssid.trim(),
      expected_bssids: form.bssidsText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      expected_auth_modes: form.authModesText
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      official_portal_domain: form.officialPortalDomain.trim() || null,
      notes: form.notes.trim(),
    };

    if (!payload.name || !payload.ssid) {
      setError("Profile name and SSID are required.");
      return;
    }

    setSaving(true);
    try {
      if (editingId !== null) {
        await api.updateTrustedProfile(editingId, payload);
      } else {
        await api.createTrustedProfile(payload);
      }
      resetForm();
      await onRefreshProfiles();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: number) => {
    setError(null);
    try {
      await api.deleteTrustedProfile(id);
      if (editingId === id) {
        resetForm();
      }
      await onRefreshProfiles();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete profile");
    }
  };

  return (
    <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
      {/* Profiles Table */}
      <div className="xl:col-span-2 gs-panel p-4 space-y-3">
        <div className="flex items-center justify-between border-b border-[#263344] pb-2.5">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-[#22C55E]" />
            <h2 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
              Configured Trusted Network Profiles ({profiles.length})
            </h2>
          </div>
        </div>

        {profiles.length === 0 ? (
          <div className="py-10 text-center text-xs text-[#93A4B8]">
            No trusted profiles saved in SQLite yet. Add your campus, home, or office Wi-Fi
            baseline using the editor panel.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#263344] text-[11px] font-mono uppercase text-[#93A4B8]">
                  <th className="py-2 pr-3">Name</th>
                  <th className="py-2 pr-3">SSID</th>
                  <th className="py-2 pr-3">Expected BSSIDs</th>
                  <th className="py-2 pr-3">Auth Modes</th>
                  <th className="py-2 pr-3">Portal Domain</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#263344]/60">
                {profiles.map((prof) => (
                  <tr key={prof.id} className="hover:bg-[#101722]">
                    <td className="py-2.5 pr-3 font-medium text-[#E8EEF5]">{prof.name}</td>
                    <td className="py-2.5 pr-3 font-mono text-[#E8EEF5]">{prof.ssid}</td>
                    <td className="py-2.5 pr-3 font-mono text-[11px] text-[#93A4B8]">
                      {prof.expected_bssids.length > 0
                        ? prof.expected_bssids.join(", ")
                        : "Unpinned"}
                    </td>
                    <td className="py-2.5 pr-3 font-mono text-[11px] text-[#93A4B8]">
                      {prof.expected_auth_modes.length > 0
                        ? prof.expected_auth_modes.join(", ")
                        : "Unpinned"}
                    </td>
                    <td className="py-2.5 pr-3 font-mono text-[11px] text-[#93A4B8]">
                      {prof.official_portal_domain ?? "—"}
                    </td>
                    <td className="py-2.5 text-right space-x-2 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => startEdit(prof)}
                        className="text-[#3985FF] hover:text-[#E8EEF5]"
                        title="Edit profile"
                      >
                        <Pencil className="w-3.5 h-3.5 inline" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(prof.id)}
                        className="text-[#EF4444] hover:text-[#EF4444]/80"
                        title="Delete profile"
                      >
                        <Trash2 className="w-3.5 h-3.5 inline" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Create / Edit Form */}
      <form onSubmit={handleSubmit} className="gs-panel p-4 space-y-3 h-fit">
        <div className="flex items-center justify-between border-b border-[#263344] pb-2.5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#93A4B8]">
            {editingId !== null ? `Edit Profile #${editingId}` : "Add Trusted Profile"}
          </h3>
          {editingId !== null && (
            <button
              type="button"
              onClick={resetForm}
              className="text-xs text-[#3985FF] hover:underline"
            >
              Cancel Edit
            </button>
          )}
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">Profile Name</label>
          <input
            type="text"
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
            placeholder="University Main Wi-Fi"
            className="gs-input text-xs"
          />
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">Exact SSID</label>
          <input
            type="text"
            value={form.ssid}
            onChange={(e) => setForm({ ...form, ssid: e.target.value })}
            placeholder="Campus_WiFi"
            className="gs-input font-mono text-xs"
          />
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">
            Expected BSSIDs (comma-separated MACs)
          </label>
          <input
            type="text"
            value={form.bssidsText}
            onChange={(e) => setForm({ ...form, bssidsText: e.target.value })}
            placeholder="AA:BB:CC:DD:EE:01, AA:BB:CC:DD:EE:02"
            className="gs-input font-mono text-xs"
          />
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">
            Expected Security Modes (comma-separated)
          </label>
          <input
            type="text"
            value={form.authModesText}
            onChange={(e) => setForm({ ...form, authModesText: e.target.value })}
            placeholder="WPA2_ENTERPRISE, WPA3_PSK"
            className="gs-input font-mono text-xs"
          />
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">
            Official Portal Domain (Optional)
          </label>
          <input
            type="text"
            value={form.officialPortalDomain}
            onChange={(e) => setForm({ ...form, officialPortalDomain: e.target.value })}
            placeholder="wifi.campus.edu"
            className="gs-input font-mono text-xs"
          />
        </div>

        <div>
          <label className="block text-[11px] text-[#93A4B8] mb-1">Notes</label>
          <textarea
            rows={2}
            value={form.notes}
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
            placeholder="Verified IT helpdesk reference..."
            className="gs-input text-xs"
          />
        </div>

        {error && (
          <div className="text-xs text-[#EF4444] bg-[#EF4444]/10 border border-[#EF4444]/30 rounded px-2.5 py-1.5">
            {error}
          </div>
        )}

        <button type="submit" className="gs-btn-primary w-full" disabled={saving}>
          <Plus className="w-3.5 h-3.5" />
          <span>{saving ? "Saving..." : editingId !== null ? "Update Profile" : "Save Profile"}</span>
        </button>
      </form>
    </div>
  );
};

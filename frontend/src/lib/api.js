// API helpers — thin wrappers over apiClient. Names match the legacy
// services/api.js exports so call sites stay stable. JSON routes are under
// /api; sign-in (/auth) and /health are at the root.
import { ApiError, apiClient } from "@/lib/apiClient";

// ── Analytics ────────────────────────────────────────────────────────────────
export const fetchAnalytics = (page = 1, pageSize = 20) =>
  apiClient.get("/api/analytics", { params: { page, page_size: pageSize } });

export const fetchRecentOpens = (limit = 10) =>
  apiClient.get("/api/analytics/recent-opens", { params: { limit } });

export const fetchUnopenedEmails = (days = 5) =>
  apiClient.get("/api/unopened-emails", { params: { days } });

export const fetchCompanyAnalytics = () => apiClient.get("/api/company-analytics");
export const fetchCompanies = () => apiClient.get("/api/companies");
export const fetchCompanyDetails = (companyName) =>
  apiClient.get(`/api/company/${encodeURIComponent(companyName)}`);
export const fetchCompanyEmails = (companyName) =>
  apiClient.get(`/api/company/${encodeURIComponent(companyName)}/emails`);

// ── Contacts ─────────────────────────────────────────────────────────────────
export const uploadContacts = (file, onUploadProgress) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiClient.post("/api/contacts/upload", formData, { onUploadProgress });
};

export const confirmImport = ({ listName, source, contacts }) =>
  apiClient.post("/api/contacts", { list_name: listName, source, contacts });

export const listContactLists = () => apiClient.get("/api/contacts/lists");
export const getContactList = (id) => apiClient.get(`/api/contacts/lists/${id}`);
export const updateContactList = (id, data) =>
  apiClient.put(`/api/contacts/lists/${id}`, data);
export const deleteContactList = (id) =>
  apiClient.delete(`/api/contacts/lists/${id}`);

// ── Templates ────────────────────────────────────────────────────────────────
export const listTemplates = () => apiClient.get("/api/templates");
export const createTemplate = (data) => apiClient.post("/api/templates", data);
export const updateTemplate = (id, data) =>
  apiClient.put(`/api/templates/${id}`, data);
export const deleteTemplate = (id) => apiClient.delete(`/api/templates/${id}`);

// ── Campaigns ────────────────────────────────────────────────────────────────
export const listCampaigns = () => apiClient.get("/api/campaigns");
export const getCampaignPreview = (id) =>
  apiClient.get(`/api/campaigns/${id}/preview`);
export const getCampaignMetrics = (id) =>
  apiClient.get(`/api/campaigns/${id}/metrics`);
export const getCampaignUnopened = (id, params = {}) =>
  apiClient.get(`/api/campaigns/${id}/unopened`, { params });
export const getCampaignContactOpens = (id, recruiterId) =>
  apiClient.get(`/api/campaigns/${id}/contacts/${recruiterId}/opens`);
export const getSendProgress = async (id) => {
  try {
    return await apiClient.get(`/api/campaigns/${id}/send-progress`);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
};
// Both only queue the emails; progress comes from getSendProgress.
export const sendCampaign = (id) => apiClient.post(`/api/campaigns/${id}/send`, null);
export const runCampaignFollowUps = (id) =>
  apiClient.post(`/api/campaigns/${id}/follow-ups/run`, null);
export const createCampaign = (data) => apiClient.post("/api/campaigns", data);
export const updateCampaign = (id, data) =>
  apiClient.put(`/api/campaigns/${id}`, data);
export const deleteCampaign = (id) => apiClient.delete(`/api/campaigns/${id}`);

// ── Auth ─────────────────────────────────────────────────────────────────────
export const fetchMe = () => apiClient.get("/auth/me");
export const logout = () => apiClient.post("/auth/logout", null);

// ── Settings ────────────────────────────────────────────────────────────────
export const fetchSettings = () => apiClient.get("/api/users/settings");
export const updateSettings = (data) => apiClient.patch("/api/users/settings", data);
export const uploadResume = (file, onUploadProgress) => {
  const formData = new FormData();
  formData.append("file", file);
  return apiClient.post("/api/users/resume", formData, { onUploadProgress });
};
export const deleteResume = () => apiClient.delete("/api/users/resume");

// ── Onboarding ──────────────────────────────────────────────────────────────
export const fetchOnboardingStatus = () => apiClient.get("/api/onboarding/status");

// ── Health (used by ColdStartBanner) ────────────────────────────────────────
export const fetchHealth = () => apiClient.get("/health");

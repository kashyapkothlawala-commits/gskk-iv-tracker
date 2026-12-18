// Supabase settings. The publishable (anon) key is meant to be public: access is enforced by the
// database rules in supabase/setup.sql. Leave empty to serve the public data folder without login.
window.VOLEDGE = {
  SUPABASE_URL: '',
  SUPABASE_KEY: '',
  CONTACT: '',   // shown to users without access, e.g. a WhatsApp number
};

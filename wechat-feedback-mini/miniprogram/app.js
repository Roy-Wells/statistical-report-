const api = require('./utils/api');
const config = require('./config');
App({
  globalData: { context: null, sessionPromise: null },
  async ensureSession() {
    if (this.globalData.sessionPromise) return this.globalData.sessionPromise;
    this.globalData.sessionPromise = this.loadSession();
    try { return await this.globalData.sessionPromise; }
    finally { this.globalData.sessionPromise = null; }
  },
  async loadSession() {
    if (api.token()) {
      try { const result = await api.request('/context'); this.globalData.context = result; return result; }
      catch (error) {
        if (error.status !== 401 && error.status !== 403) throw error;
        api.clearToken(); this.globalData.context = null;
        if (error.status === 403) api.toast(error.message);
      }
    }
    if (!config.devLogin && !wx.getStorageSync('field_feedback_manual_logout')) {
      try {
        const code = await api.wxLogin();
        const result = await api.request('/auth/login', { method: 'POST', data: { code }, auth: false });
        if (result.bound) { api.setToken(result.access_token); const context = await api.request('/context'); this.globalData.context = context; return context; }
      } catch (error) { if (error.status === 409 || error.status === 403) api.toast(error.message); else if (error.status !== 401) throw error; }
    }
    const pages = getCurrentPages();
    if (!pages.length || pages[pages.length - 1].route !== 'pages/bind/index') wx.navigateTo({ url: '/pages/bind/index' });
    return null;
  },
  async acceptLogin(result) {
    api.setToken(result.access_token);
    wx.removeStorageSync('field_feedback_manual_logout');
    this.globalData.context = await api.request('/context');
    return this.globalData.context;
  }
});

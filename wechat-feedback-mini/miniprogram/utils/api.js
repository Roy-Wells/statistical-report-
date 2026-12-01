const config = require('../config');
const TOKEN_KEY = 'field_feedback_mini_token';
const token = () => wx.getStorageSync(TOKEN_KEY) || '';
const setToken = value => wx.setStorageSync(TOKEN_KEY, value);
const clearToken = () => wx.removeStorageSync(TOKEN_KEY);
function errorFor(status, data) {
  const detail = data && data.detail;
  const message = typeof detail === 'string' ? detail : (detail && detail.message) || (Array.isArray(detail) ? '信息校验失败，请检查填写内容' : `请求失败（${status}）`);
  return Object.assign(new Error(message), {status});
}
function request(path, options = {}) {
  return new Promise((resolve, reject) => wx.request({
    url: config.apiBase.replace(/\/$/, '') + path,
    method: options.method || 'GET', data: options.data, timeout: 20000,
    header: { 'content-type': 'application/json', ...(options.auth === false ? {} : { Authorization: 'Bearer ' + token() }) },
    success(res) { if (res.statusCode >= 200 && res.statusCode < 300) resolve(res.data); else reject(errorFor(res.statusCode,res.data)); },
    fail() { reject(Object.assign(new Error('网络连接异常，请稍后重试'),{status:0})); }
  }));
}
function upload(path, uploadKey, onProgress) {
  return new Promise((resolve,reject) => {
    const task=wx.uploadFile({url:config.apiBase.replace(/\/$/,'')+'/uploads',filePath:path,name:'file',formData:{upload_key:uploadKey},header:{Authorization:'Bearer '+token()},timeout:60000,
      success(res){let data;try{data=JSON.parse(res.data)}catch{data={}}if(res.statusCode>=200&&res.statusCode<300&&data.upload_id)resolve(data);else reject(errorFor(res.statusCode,data));},
      fail(){reject(Object.assign(new Error('图片上传失败，请重试'),{status:0}));}});
    if (task && task.onProgressUpdate && onProgress) task.onProgressUpdate(e=>onProgress(e.progress));
  });
}
function download(id, filename) {
  return new Promise((resolve,reject)=>wx.downloadFile({url:config.apiBase.replace(/\/$/,'')+'/attachments/'+id,header:{Authorization:'Bearer '+token()},timeout:60000,
    success(res){if(res.statusCode!==200){reject(errorFor(res.statusCode,{}));return;}const ext=(filename||'').split('.').pop().toLowerCase();if(['jpg','jpeg','png','webp'].includes(ext)){wx.previewImage({urls:[res.tempFilePath]});resolve();}else{wx.openDocument({filePath:res.tempFilePath,fileType:ext,showMenu:false,success:resolve,fail:()=>reject(new Error('该附件暂无法打开'))});}},fail:()=>reject(new Error('附件下载失败，请稍后重试'))}));
}
const wxLogin=()=>new Promise((resolve,reject)=>wx.login({success:r=>r.code?resolve(r.code):reject(new Error('微信登录未返回凭证')),fail:()=>reject(new Error('微信登录失败，请重试'))}));
const toast=title=>wx.showToast({title:String(title||'操作失败').slice(0,35),icon:'none',duration:2400});
const key=()=>`${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
const date=value=>String(value||'').replace('T',' ').replace('+08:00','').slice(0,16);
const label=(status,labels)=>labels[status]||status;
module.exports={request,upload,download,token,setToken,clearToken,wxLogin,toast,key,date,label};

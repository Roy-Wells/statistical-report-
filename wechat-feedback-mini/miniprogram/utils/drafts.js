const api=require('./api');
const fs=()=>wx.getFileSystemManager();
const prefix=(uid,kind)=>`field-feedback-draft:${uid}:${kind}`;
function load(uid,kind,defaults){try{return {...defaults,...(wx.getStorageSync(prefix(uid,kind))||{})}}catch{return defaults}}
function save(uid,kind,value){wx.setStorageSync(prefix(uid,kind),value)}
function clear(uid,kind,photos=[]){wx.removeStorageSync(prefix(uid,kind));photos.forEach(p=>{if(p.path)try{fs().unlink({filePath:p.path,fail:()=>{}})}catch{}})}
function persist(tempPath){return new Promise((resolve,reject)=>fs().saveFile({tempFilePath:tempPath,success:r=>resolve(r.savedFilePath),fail:()=>reject(new Error('图片本地保存失败，请检查手机空间'))}))}
async function pick(existing, onChange){
  if(existing.length>=5){api.toast('每次最多5张图片');return existing}
  const media=await new Promise((resolve,reject)=>wx.chooseMedia({count:5-existing.length,mediaType:['image'],sourceType:['album','camera'],sizeType:['compressed'],success:resolve,fail:reject}));
  const list=[...existing];for(const f of media.tempFiles||[]){if(f.size>10*1024*1024){api.toast('单张图片不能超过10MB');continue}try{const path=await persist(f.tempFilePath);list.push({path,key:api.key(),uploadId:'',status:'ready',progress:0});onChange([...list]);}catch(e){api.toast(e.message)}}return list;
}
async function remove(photos,index){const item=photos[index];if(item&&item.uploadId){try{await api.request('/uploads/'+item.uploadId,{method:'DELETE'})}catch{}}if(item&&item.path)try{fs().unlink({filePath:item.path,fail:()=>{}})}catch{}return photos.filter((_,i)=>i!==index)}
async function uploadAll(photos,onChange){const result=photos.map(p=>({...p}));for(let i=0;i<result.length;i++){const item=result[i];if(item.uploadId)continue;item.status='uploading';onChange([...result]);try{const server=await api.upload(item.path,item.key,progress=>{item.progress=progress;onChange([...result])});item.uploadId=server.upload_id;item.status='uploaded';item.progress=100;onChange([...result]);}catch(error){item.status='failed';onChange([...result]);throw error;}}return result;}
function preview(photos,index){if(photos[index])wx.previewImage({current:photos[index].path,urls:photos.map(p=>p.path)})}
module.exports={load,save,clear,pick,remove,uploadAll,preview};

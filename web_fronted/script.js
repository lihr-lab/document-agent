// ========== DOM 元素 ==========
let uploadedFiles = [];
let templateFile = null;
let sessionId = null;
const API_BASE = 'http://127.0.0.1:5000';

// ========== 等待页面加载完成 ==========
document.addEventListener('DOMContentLoaded', function() {
    init();
});

// ========== 初始化 ==========
function init() {
    console.log('初始化开始...');
    checkApiHealth();
    
    // 文档上传
    const selectFileBtn = document.getElementById('selectFileBtn');
    const fileInput = document.getElementById('fileInput');
    const uploadArea = document.getElementById('uploadArea');
    
    if (selectFileBtn) {
        selectFileBtn.onclick = function() {
            console.log('点击选择文件按钮');
            fileInput.click();
        };
        console.log('✅ 绑定选择文件按钮');
    } else {
        console.log('❌ 找不到 selectFileBtn');
    }
    
    if (fileInput) {
        fileInput.onchange = handleFileSelect;
        console.log('✅ 绑定文件输入');
    } else {
        console.log('❌ 找不到 fileInput');
    }
    
    if (uploadArea) {
        uploadArea.ondrop = handleDrop;
        uploadArea.ondragover = function(e) {
            e.preventDefault();
            uploadArea.style.borderColor = '#4F46E5';
        };
        uploadArea.ondragleave = function(e) {
            uploadArea.style.borderColor = '#E5E7EB';
        };
        console.log('✅ 绑定拖拽上传');
    } else {
        console.log('❌ 找不到 uploadArea');
    }
    
    // 模板上传
    const templateUpload = document.getElementById('templateUpload');
    const templateInput = document.getElementById('templateInput');
    
    if (templateUpload) {
        templateUpload.onclick = function() {
            console.log('点击上传模板');
            templateInput.click();
        };
        console.log('✅ 绑定模板上传按钮');
    } else {
        console.log('❌ 找不到 templateUpload');
    }
    
    if (templateInput) {
        templateInput.onchange = handleTemplateSelect;
        console.log('✅ 绑定模板输入');
    } else {
        console.log('❌ 找不到 templateInput');
    }
    
    // 其他按钮
    const clearBtn = document.getElementById('clearFiles');
    if (clearBtn) {
        clearBtn.onclick = clearFiles;
        console.log('✅ 绑定清空按钮');
    }
    
    const removeBtn = document.getElementById('removeTemplate');
    if (removeBtn) {
        removeBtn.onclick = removeTemplate;
        console.log('✅ 绑定移除模板按钮');
    }
    
    const toggleBtn = document.getElementById('toggleConfig');
    if (toggleBtn) {
        toggleBtn.onclick = toggleConfig;
        console.log('✅ 绑定配置折叠按钮');
    }
    
    const startButton = document.getElementById('startBtn');
    if (startButton) {
        startButton.onclick = startProcessing;
        console.log('✅ 绑定开始按钮');
    }
    
    const downloadBtn = document.getElementById('downloadBtn');
    if (downloadBtn) {
        downloadBtn.onclick = downloadResult;
        console.log('✅ 绑定下载按钮');
    }
    
    const closeErrorBtn = document.getElementById('closeError');
    if (closeErrorBtn) {
        closeErrorBtn.onclick = function() {
            document.getElementById('errorArea').style.display = 'none';
        };
        console.log('✅ 绑定关闭错误按钮');
    }
    
    // 配置滑块
    setupSliders();
    
    console.log('初始化完成！');
}

async function checkApiHealth() {
    try {
        await apiFetch('/api/health', {method: 'GET'});
        console.log('✅ 后端 API 连接正常');
    } catch (error) {
        console.warn('⚠️ 后端 API 暂不可用:', error.message);
    }
}

async function apiFetch(path, options = {}) {
    const url = `${API_BASE}${path}`;
    let response;
    try {
        response = await fetch(url, options);
    } catch (error) {
        throw new Error(
            `无法连接后端服务（${url}）。请确认 Flask 已在 127.0.0.1:5000 启动，并使用项目的 document-agent Python 环境运行 api_server.py。`
        );
    }

    const contentType = response.headers.get('content-type') || '';
    const body = contentType.includes('application/json')
        ? await response.json()
        : await response.text();

    if (!response.ok) {
        const message = typeof body === 'object' && body.error ? body.error : String(body).slice(0, 300);
        throw new Error(`后端请求失败（HTTP ${response.status}）：${message}`);
    }
    return body;
}

// ========== 处理文件选择 ==========
function handleFileSelect(e) {
    console.log('文件被选择', e.target.files);
    const files = Array.from(e.target.files);
    addFiles(files);
}

// ========== 处理拖拽上传 ==========
function handleDrop(e) {
    e.preventDefault();
    console.log('文件被拖拽', e.dataTransfer.files);
    const files = Array.from(e.dataTransfer.files);
    addFiles(files);
}

// ========== 添加文件 ==========
function addFiles(files) {
    const validFiles = files.filter(f => {
        const ext = f.name.split('.').pop().toLowerCase();
        return ['pdf', 'docx', 'doc', 'png', 'jpg', 'jpeg'].includes(ext);
    });
    
    console.log('有效文件数:', validFiles.length);
    uploadedFiles.push(...validFiles);
    updateFileList();
    checkStartButton();
}

// ========== 更新文件列表UI ==========
function updateFileList() {
    const fileItems = document.getElementById('fileItems');
    const fileCount = document.getElementById('fileCount');
    const clearBtn = document.getElementById('clearFiles');
    
    fileCount.textContent = uploadedFiles.length;
    clearBtn.style.display = uploadedFiles.length > 0 ? 'block' : 'none';
    
    if (uploadedFiles.length === 0) {
        fileItems.innerHTML = '<div class="empty-state">暂无文件</div>';
        return;
    }
    
    fileItems.innerHTML = uploadedFiles.map((file, index) => `
        <div class="file-item">
            <div class="file-info">
                <i class="fas ${getFileIcon(file.name)}"></i>
                <div>
                    <div class="file-name">${escapeHtml(file.name)}</div>
                    <div class="file-size">${formatFileSize(file.size)}</div>
                </div>
            </div>
            <button class="btn-remove-file" onclick="removeFile(${index})">
                <i class="fas fa-times"></i>
            </button>
        </div>
    `).join('');
}

// ========== 移除文件 ==========
function removeFile(index) {
    uploadedFiles.splice(index, 1);
    updateFileList();
    checkStartButton();
}

// ========== 清空所有文件 ==========
function clearFiles() {
    uploadedFiles = [];
    const fileInput = document.getElementById('fileInput');
    if (fileInput) fileInput.value = '';
    updateFileList();
    checkStartButton();
}

// ========== 处理模板选择 ==========
function handleTemplateSelect(e) {
    const file = e.target.files[0];
    console.log('模板被选择:', file);
    if (file) {
        templateFile = file;
        updateTemplateUI();
        readTemplateHeaders(file);
        checkStartButton();
    }
}

// ========== 更新模板UI ==========
function updateTemplateUI() {
    const templateUpload = document.getElementById('templateUpload');
    const templateInfo = document.getElementById('templateInfo');
    
    templateUpload.style.display = 'none';
    templateInfo.style.display = 'flex';
    document.getElementById('templateName').textContent = templateFile.name;
}

// ========== 移除模板 ==========
function removeTemplate() {
    templateFile = null;
    const templateInput = document.getElementById('templateInput');
    const templateUpload = document.getElementById('templateUpload');
    const templateInfo = document.getElementById('templateInfo');
    const fieldsPreview = document.getElementById('fieldsPreview');
    
    if (templateInput) templateInput.value = '';
    if (templateUpload) templateUpload.style.display = 'block';
    if (templateInfo) templateInfo.style.display = 'none';
    if (fieldsPreview) fieldsPreview.style.display = 'none';
    checkStartButton();
}

// ========== 读取模板表头 ==========
function readTemplateHeaders(file) {
    const reader = new FileReader();
    reader.onload = function(e) {
        const data = new Uint8Array(e.target.result);
        const workbook = XLSX.read(data, {type: 'array'});
        const firstSheet = workbook.Sheets[workbook.SheetNames[0]];
        const headers = XLSX.utils.sheet_to_json(firstSheet, {header: 1})[0];
        
        const fieldsList = document.getElementById('fieldsList');
        fieldsList.innerHTML = headers.map(h => `<span class="field-tag">${escapeHtml(h)}</span>`).join('');
        document.getElementById('fieldsPreview').style.display = 'block';
    };
    reader.readAsArrayBuffer(file);
}

// ========== 检查开始按钮状态 ==========
function checkStartButton() {
    const startBtn = document.getElementById('startBtn');
    startBtn.disabled = !(uploadedFiles.length > 0 && templateFile);
}

// ========== 开始处理 ==========
async function startProcessing() {
    if (!uploadedFiles.length || !templateFile) return;
    
    const progressArea = document.getElementById('progressArea');
    const resultArea = document.getElementById('resultArea');
    const errorArea = document.getElementById('errorArea');
    const startBtn = document.getElementById('startBtn');
    
    progressArea.style.display = 'block';
    resultArea.style.display = 'none';
    errorArea.style.display = 'none';
    startBtn.disabled = true;
    
    const formData = new FormData();
    uploadedFiles.forEach(file => {
        formData.append('files', file);
    });
    formData.append('template', templateFile);
    
    try {
        updateProgress(10, '上传文件中...');
        
        const uploadData = await apiFetch('/api/upload', {
            method: 'POST',
            body: formData
        });
        
        if (!uploadData.success) throw new Error(uploadData.error);
        
        sessionId = uploadData.session_id;
        updateProgress(30, '文件上传完成，开始处理...');
        
        const getValue = (id, fallback) => {
            const el = document.getElementById(id);
            if (!el || typeof el.value === 'undefined' || el.value === null || el.value === '') {
                return fallback;
            }
            return el.value;
        };

        const config = {
            chunk_size: parseInt(getValue('chunkSize', '1000'), 10),
            chunk_overlap: parseInt(getValue('chunkOverlap', '200'), 10),
            confidence_threshold: parseFloat(getValue('confidenceThreshold', '0.6')),
            llm_model: getValue('llmModel', 'qwen3.5-flash'),
            extraction_method: getValue('extractionMethod', 'hybrid'),
            output_mode: getValue('outputFormat', 'separate'),
            file_format: getValue('fileFormat', 'xlsx'),
            enable_contract_audit: true,
            expand_fields_with_discovery: Boolean(document.getElementById('expandFieldsDiscovery')?.checked)
        };
        
        const processData = await apiFetch(`/api/process/${sessionId}`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(config)
        });
        
        if (!processData.success) throw new Error(processData.error);
        
        updateProgress(100, '处理完成！');
        displayResults(processData);
        
        // 保存到历史
        const history = JSON.parse(localStorage.getItem('doc_extract_history') || '[]');
        history.unshift({
            sessionId: sessionId,
            file_count: processData.file_count,
            headers: processData.headers,
            time: new Date().toLocaleString(),
            data: processData
        });
        localStorage.setItem('doc_extract_history', JSON.stringify(history.slice(0, 20)));
        
    } catch (error) {
        console.error('处理失败:', error);
        showError(error.message);
    } finally {
        startBtn.disabled = false;
        setTimeout(() => {
            document.getElementById('progressArea').style.display = 'none';
        }, 2000);
    }
}

// ========== 更新进度 ==========
function updateProgress(percent, message) {
    const progressBar = document.getElementById('progressBar');
    const progressStatus = document.getElementById('progressStatus');
    const progressDetails = document.getElementById('progressDetails');
    
    if (progressBar) progressBar.style.width = `${percent}%`;
    if (progressStatus) progressStatus.textContent = message;
    if (progressDetails) progressDetails.textContent = `${Math.round(percent)}% 完成`;
}

// ========== 显示结果 ==========
function displayResults(data) {
    let success = 0;
    data.data.forEach(row => {
        let ok = true;
        data.headers.forEach(h => {
            if (!row[h] || String(row[h]).includes('ERROR')) ok = false;
        });
        if (ok) success++;
    });
    
    const statsGrid = document.getElementById('statsGrid');
    statsGrid.innerHTML = `
        <div class="stat-card"><i class="fas fa-file-alt"></i><div class="stat-value">${data.file_count}</div><div class="stat-label">处理文档数</div></div>
        <div class="stat-card"><i class="fas fa-tags"></i><div class="stat-value">${data.headers.length}</div><div class="stat-label">提取字段数</div></div>
        <div class="stat-card"><i class="fas fa-chart-line"></i><div class="stat-value">${Math.round(success/data.file_count*100)}%</div><div class="stat-label">成功率</div></div>
        <div class="stat-card"><i class="fas fa-clock"></i><div class="stat-value">${new Date().toLocaleTimeString()}</div><div class="stat-label">完成时间</div></div>
    `;
    
    const thead = document.getElementById('tableHead');
    const tbody = document.getElementById('tableBody');
    
    thead.innerHTML = `<tr><th>#</th>${data.headers.map(h => `<th>${escapeHtml(h)}</th>`).join('')}<th>文件名</th></tr>`;
    tbody.innerHTML = data.data.map((row, i) => `
        <tr>
            <td>${i+1}</td>
            ${data.headers.map(h => `<td>${escapeHtml(String(row[h] || '-'))}</td>`).join('')}
            <td>${escapeHtml(row.文件名 || '-')}</td>
        </tr>
    `).join('');
    
    const resultArea = document.getElementById('resultArea');
    resultArea.style.display = 'block';
    resultArea.scrollIntoView({behavior: 'smooth'});
}

// ========== 下载结果 ==========
async function downloadResult() {
    if (!sessionId) return;
    window.location.href = `${API_BASE}/api/download/${sessionId}`;
}

// ========== 显示错误 ==========
function showError(message) {
    document.getElementById('errorMessage').textContent = message;
    const errorArea = document.getElementById('errorArea');
    errorArea.style.display = 'flex';
    errorArea.scrollIntoView({behavior: 'smooth'});
}

// ========== 工具函数 ==========
function getFileIcon(filename) {
    const ext = filename.split('.').pop().toLowerCase();
    const icons = {
        pdf: 'fa-file-pdf',
        docx: 'fa-file-word',
        doc: 'fa-file-word',
        png: 'fa-file-image',
        jpg: 'fa-file-image',
        jpeg: 'fa-file-image'
    };
    return icons[ext] || 'fa-file';
}

function formatFileSize(bytes) {
    if (bytes === 0) return '0 Bytes';
    const k = 1024;
    const sizes = ['Bytes', 'KB', 'MB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return parseFloat((bytes / Math.pow(k, i)).toFixed(2)) + ' ' + sizes[i];
}

function escapeHtml(text) {
    if (!text) return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function toggleConfig() {
    const configBody = document.getElementById('configBody');
    const icon = document.querySelector('#toggleConfig i');
    
    if (configBody.style.display === 'none') {
        configBody.style.display = 'block';
        icon.className = 'fas fa-chevron-up';
    } else {
        configBody.style.display = 'none';
        icon.className = 'fas fa-chevron-down';
    }
}

function setupSliders() {
    const chunkSize = document.getElementById('chunkSize');
    const chunkSizeValue = document.getElementById('chunkSizeValue');
    if (chunkSize && chunkSizeValue) {
        chunkSize.oninput = () => chunkSizeValue.textContent = chunkSize.value;
    }
    
    const chunkOverlap = document.getElementById('chunkOverlap');
    const chunkOverlapValue = document.getElementById('chunkOverlapValue');
    if (chunkOverlap && chunkOverlapValue) {
        chunkOverlap.oninput = () => chunkOverlapValue.textContent = chunkOverlap.value;
    }
    
    const confidence = document.getElementById('confidenceThreshold');
    const confidenceValue = document.getElementById('confidenceValue');
    if (confidence && confidenceValue) {
        confidence.oninput = () => confidenceValue.textContent = confidence.value;
    }
}

// 全局函数
window.removeFile = removeFile;

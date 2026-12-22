(function(root) {
  'use strict';
  const messages = {
    QUOTA_EXCEEDED: '今日材料数或页数已达上限，请联系管理员',
    DISK_FULL: '服务器存储空间不足，请联系管理员', // plain-writing:quote 保留既有错误提示
    TOO_MANY_ATTEMPTS: '尝试过于频繁，请稍后再试', // plain-writing:quote 用户指定的错误提示原文

    UNAUTHORIZED: '会话已过期，请重新登录',
    BAD_CREDENTIALS: '用户名或密码错误',
    LOCKED: '账号已锁定，请稍后重试',

    PASSWORD_CHANGE_REQUIRED: '请先修改临时密码',
    FORBIDDEN: '没有操作权限',
    CSRF: '请求校验失败，请刷新页面重试',

    NOT_FOUND: '材料或账号不存在',
    CONFLICT: '保存冲突，请载入最新内容后重试',
    BUSY_BATCH: '仍有材料正在识别，请稍后结束作业',

    NOT_READY: '材料还有未完成或异常页面，请先处理',
    LAST_ADMIN: '不能停用最后一个管理员或将其改为经办人',

    IMAGE_PURGED: '原件已按保留期清理',
    BAD_REQUEST: '请求参数不正确',
    UNSUPPORTED_TYPE: '不支持的图片格式',

    TOO_LARGE: '文件或页数超过服务限制',

    BUSY: '服务器繁忙，请稍后重试',
    NOT_CONFIGURED: '模型服务尚未配置',
    UPSTREAM_TIMEOUT: '模型服务响应超时',

    UPSTREAM_UNREACHABLE: '暂时无法连接模型服务',
    UPSTREAM_HTTP: '模型服务返回错误',
    UPSTREAM_BAD_RESPONSE: '模型服务返回的数据无法读取',

    INTERNAL: '服务器处理失败，请稍后重试',
    NETWORK: '网络连接失败，请检查连接后重试',
    INVALID_RESPONSE: '服务器响应无效，请稍后重试',

    PASSWORD_POLICY: '密码至少 8 位，须同时包含字母和数字，且不能与用户名相同',
    USER_EXISTS: '用户名已存在',

    USERNAME_EXISTS: '用户名已存在'
  };

  function queryString(query) {
    const pairs = [];
    Object.keys(query || {}).forEach(function(key) {
      const value = query[key];
      if(value !== undefined && value !== null && value !== '')
        pairs.push(encodeURIComponent(key) + '=' + encodeURIComponent(String(value)));
    });
    return pairs.length ? '?' + pairs.join('&') : '';
  }

  function apiError(status, data) {
    const detail = data && data.error || {}, code = detail.code || 'INTERNAL';
    const fixed = ['QUOTA_EXCEEDED', 'DISK_FULL', 'TOO_MANY_ATTEMPTS'].includes(code);
    const message = fixed ? messages[code] : typeof detail.message === 'string' &&
      /[\u3400-\u9fff]/.test(detail.message) ? detail.message : (messages[code] ||
        '操作失败，请稍后重试');
    const error = new Error(message);
    error.name = 'OCRApiError';
    error.code = code;
    error.status = status;
    error.retryable = !!detail.retryable;
    error.data = data || {};
    error.document = data && data.document || detail.document;
    error.page = data && data.page || detail.page;
    return error;
  }

  const RETRY_DELAYS = [1000, 2000];

  function create(configuration) {
    const config = configuration || {};
    let reauthenticate = config.reauthenticate, loginFlight = null, authGeneration = 0;
    const fetcher = config.fetch || function(url, options) {
      return root.fetch(url, options);
    };
    const pause = config.sleep || function(ms) {
      return new Promise(function(resolve) {
        setTimeout(resolve, ms);
      });
    };

    async function request(path, options) {
      const opts = options || {}, method = opts.method || 'GET', headers = Object.assign(
        {}, opts.headers || {});
      if(method !== 'GET' && method !== 'HEAD')
        headers['X-OCR-Request'] = '1';
      let body = opts.body;
      if(body !== undefined && !opts.raw) {
        headers['Content-Type'] = 'application/json';
        body = JSON.stringify(body);
      }
      const init = {
        method: method,
        headers: headers,
        credentials: 'same-origin',
        cache: 'no-store'
      };
      if(opts.keepalive)
        init.keepalive = true;
      if(body !== undefined)
        init.body = body;
      if(opts.signal)
        init.signal = opts.signal;
      const requestGeneration = authGeneration;

      async function perform(replayed) {
        let response;
        try {
          response = await fetcher('/api' + path, init);
        }
        catch(error) {
          if(error && error.name === 'AbortError')
            throw error;
          throw apiError(0, {
            error: {
              code: 'NETWORK',
              retryable: true
            }
          });
        }
        let data;
        if(opts.binary && response.ok)
          return response.blob();
        try {
          data = await response.json();
        }
        catch(error) {
          throw apiError(response.status, {
            error: {
              code: 'INVALID_RESPONSE',
              retryable: true
            }
          });
        }
        if(!data || typeof data !== 'object')
          throw apiError(response.status, {
            error: {
              code: 'INVALID_RESPONSE',
              retryable: true
            }
          });
        if(!response.ok || data.ok === false) {
          const error = apiError(response.status, data);
          if(response.status === 401 && error.code !== 'BAD_CREDENTIALS' && opts
            .reauth !== false && !replayed && reauthenticate) {
            if(requestGeneration !== authGeneration)
              return perform(true);
            if(!loginFlight) {
              loginFlight = Promise.resolve().then(function() {
                return reauthenticate(error);
              }).then(function(result) {
                authGeneration++;
                return result;
              });
              loginFlight.finally(function() {
                loginFlight = null;
              }).catch(function() {
              });
            }
            await loginFlight;
            return perform(true);
          }
          throw error;
        }
        return data;
      }
      // 2026-12-09 百人压测：进场高峰时连接名额满，服务直接回 503 BUSY（请求未处理），隔 1、2 秒各重试一次。
      // 网络中断只对读取和上传页图重试；上传在名额满时常表现为连接被断开而非 503。
      // 重试的上传若遇 CONFLICT，说明前一次其实已收下（页已在排队或识别），按成功处理。
      let networkRetried = false;
      for(let attempt = 0;;attempt++) {
        try {
          return await perform(false);
        }
        catch(error) {
          if(opts.retryConflict && networkRetried && error.code === 'CONFLICT')
            return {ok: true};
          const busy = error.status === 503 && error.code === 'BUSY';
          const network = error.code === 'NETWORK' && (method === 'GET' || method === 'HEAD' || opts.retryNetwork);
          if(attempt >= RETRY_DELAYS.length || !(busy || network) || opts.retry === false ||
            opts.signal && opts.signal.aborted)
            throw error;
          networkRetried = networkRetried || network;
          await pause(RETRY_DELAYS[attempt] + Math.random() * 500);
        }
      }
    }

    function get(path, query, options) {
      return request(path + queryString(query), options);
    }

    function send(path, method, body, options) {
      return request(path, Object.assign({}, options || {}, {
        method: method,
        body: body
      }));
    }
    const id = function(value) {
      return encodeURIComponent(String(value));
    };
    const pagePath = function(documentId, pageNo) {
      return '/documents/' + id(documentId) + '/pages/' + id(pageNo);
    };
    return {
      request: request,
      setReauthenticate: function(handler) {
        reauthenticate = handler;
      },

      health: function() {
        return get('/health', null, {
          reauth: false
        });
      },

      login: function(data) {
        return send('/auth/login', 'POST', data, {
          reauth: false
        });
      },

      logout: function() {
        return send('/auth/logout', 'POST', undefined, {
          reauth: false
        });
      },

      me: function(options) {
        return get('/auth/me', null, options);
      },

      changePassword: function(data) {
        return send('/auth/password', 'POST', data, {
          reauth: false
        });
      },

      currentBatch: function() {
        return get('/batches/current');
      },

      closeBatch: function(batchId, data) {
        return send('/batches/' + id(batchId) + '/close', 'POST', data || {});
      },

      // 契约修订 46：按文件内容查是否上传过。
      checkDuplicates: function(hashes) {
        return send('/documents/duplicates', 'POST', {
          hashes: hashes
        });
      },

      createDocument: function(data) {
        return send('/documents', 'POST', data);
      },

      uploadPage: function(documentId, pageNo, image, mime) {
        return send(pagePath(documentId, pageNo) + '/image', 'PUT', image, {
          raw: true,
          retryNetwork: true,
          retryConflict: true,
          headers: {
            'Content-Type': mime || image.type || 'image/png'
          }
        });
      },

      // 契约修订 20：整份 PDF 交服务器拆页；有 XMLHttpRequest 时回报上传进度。
      uploadPdf: function(documentId, file, onProgress) {
        const path = '/documents/' + id(documentId) + '/pdf';
        if(!onProgress || typeof root.XMLHttpRequest !== 'function')
          return send(path, 'POST', file, {
            raw: true,
            headers: {
              'Content-Type': 'application/pdf'
            }
          });
        return new Promise(function(resolve, reject) {
          const xhr = new root.XMLHttpRequest();
          xhr.open('POST', '/api' + path);
          xhr.setRequestHeader('X-OCR-Request', '1');
          xhr.setRequestHeader('Content-Type', 'application/pdf');
          xhr.upload.onprogress = function(event) {
            if(event.lengthComputable)
              onProgress(event.loaded, event.total);
          };
          xhr.onload = function() {
            let data = null;
            try {
              data = JSON.parse(xhr.responseText);
            }
            catch(error) {
              data = null;
            }
            if(xhr.status >= 200 && xhr.status < 300 && data && data.ok !== false)
              resolve(data);
            else
              reject(apiError(xhr.status, data || {
                error: {
                  code: 'INVALID_RESPONSE',
                  retryable: true
                }
              }));
          };
          xhr.onerror = function() {
            reject(apiError(0, {
              error: {
                code: 'NETWORK',
                retryable: true
              }
            }));
          };
          xhr.send(file);
        });
      },

      getDocument: function(documentId) {
        return get('/documents/' + id(documentId));
      },

      getPageImage: function(pageId) {
        return get('/pages/' + id(pageId) + '/image', null, {
          binary: true
        });
      },

      updateDocument: function(documentId, data) {
        return send('/documents/' + id(documentId), 'PUT', data);
      },

      saveText: function(documentId, pageNo, data) {
        return send(pagePath(documentId, pageNo) + '/text', 'PUT', data);
      },

      restorePage: function(documentId, pageNo) {
        return send(pagePath(documentId, pageNo) + '/restore', 'POST');
      },

      retryPage: function(documentId, pageNo) {
        return send(pagePath(documentId, pageNo) + '/retry', 'POST');
      },

      cancelDocument: function(documentId) {
        return send('/documents/' + id(documentId) + '/cancel', 'POST');
      },

      recognizeRegion: function(documentId, pageNo, image) {
        return send(pagePath(documentId, pageNo) + '/region', 'POST',
          typeof image === 'string' ? {
            image: image
          } : image);
      },

      reviewDocument: function(documentId, data) {
        return send('/documents/' + id(documentId) + '/review', 'POST', data);
      },

      // 契约修订 32：银行流水跨页合并的交易明细。
      getLedger: function(documentId) {
        return get('/documents/' + id(documentId) + '/ledger');
      },

      // 契约修订 38：按当前正文生成的 Excel 文件。
      getWorkbook: function(documentId) {
        return request('/documents/' + id(documentId) + '/workbook', {
          binary: true
        });
      },

      // 契约修订 41：多份材料合并导出，先取提醒内容，再取文件，保存成功后登记。
      checkMerge: function(ids) {
        return get('/documents/merge', {
          ids: ids.join(',')
        });
      },

      getMergedWorkbook: function(ids) {
        return get('/documents/workbook', {
          ids: ids.join(',')
        }, {
          binary: true
        });
      },

      registerMergedExport: function(ids) {
        return send('/documents/export', 'POST', {
          ids: ids
        });
      },

      registerExport: function(documentId, data) {
        return send('/documents/' + id(documentId) + '/export', 'POST', data);
      },

      reorderPages: function(documentId, data) {
        return send('/documents/' + id(documentId) + '/order', 'PUT', data);
      },

      deleteDocument: function(documentId) {
        return send('/documents/' + id(documentId), 'DELETE');
      },

      listDocuments: function(query) {
        return get('/documents', query);
      },

      listUsers: function() {
        return get('/admin/users');
      },

      createUser: function(data) {
        return send('/admin/users', 'POST', data);
      },

      updateUser: function(userId, data) {
        return send('/admin/users/' + id(userId), 'PUT', data);
      },

      resetPassword: function(userId) {
        return send('/admin/users/' + id(userId) + '/reset-password', 'POST');
      },

      listAudit: function(query) {
        return get('/admin/audit', query);
      },

      exportAudit: function(query) {
        return get('/admin/audit/export', query, {
          binary: true
        });
      },

      testModel: function(data) {
        return send('/admin/settings/test-model', 'POST', data);
      },

      listModels: function() {
        return get('/admin/models');
      },

      createModel: function(data) {
        return send('/admin/models', 'POST', data);
      },

      updateModel: function(modelId, data) {
        return send('/admin/models/' + id(modelId), 'PUT', data);
      },

      deleteModel: function(modelId) {
        return send('/admin/models/' + id(modelId), 'DELETE');
      },

      activateModel: function(modelId) {
        return send('/admin/models/active', 'PUT', {id: modelId});
      },

      testModelProfile: function(data) {
        return send('/admin/models/test', 'POST', data);
      },

      listCategories: function() {
        return get('/categories');
      },

      listAdminCategories: function() {
        return get('/admin/categories');
      },
      listApiClients: function() {
        return get('/admin/api-clients');
      },
      createApiClient: function(data) {
        return send('/admin/api-clients', 'POST', data);
      },
      updateApiClient: function(clientId, data) {
        return send('/admin/api-clients/' + id(clientId), 'PUT', data);
      },
      rotateApiKey: function(clientId) {
        return send('/admin/api-clients/' + id(clientId) + '/rotate', 'POST', {});
      },

      createCategory: function(data) {
        return send('/admin/categories', 'POST', data);
      },

      updateCategory: function(categoryId, data) {
        return send('/admin/categories/' + id(categoryId), 'PUT', data);
      },

      deleteCategory: function(categoryId) {
        return send('/admin/categories/' + id(categoryId), 'DELETE');
      },

      getSettings: function() {
        return get('/admin/settings');
      },

      updateSettings: function(data) {
        return send('/admin/settings', 'PUT', data);
      },

      getStats: function() {
        return get('/admin/stats');
      }
    };
  }
  const exported = create();
  exported.create = create;
  exported.queryString = queryString;
  exported.messages = messages;
  exported.apiError = apiError;
  if(typeof module !== 'undefined' && module.exports)
    module.exports = exported;
  else
    root.OCRApi = exported;
})(typeof globalThis !== 'undefined' ? globalThis : this);

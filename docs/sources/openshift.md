# OpenShift documentation

The OpenShift docs are written in AsciiDoc in
[openshift/openshift-docs](https://github.com/openshift/openshift-docs), one branch per
release (`enterprise-4.18`, `enterprise-4.17`, ...). Indexing the sources is better than
scraping the website: no navigation noise, and sections keep their titles.

```yaml
- name: openshift-4.18
  type: git
  url: https://github.com/openshift/openshift-docs.git
  branch: enterprise-4.18
  sparse: [networking, installing, nodes, storage, security, authentication,
           post_installation_configuration, modules]
  include: ["**/*.adoc"]
  exclude: ["_unused_topics/**"]
  tags: [openshift]
  link: https://github.com/openshift/openshift-docs/blob/enterprise-4.18/{path}
```

- `sparse` checks out only those folders (the full repo is large). Most content lives in
  `modules/`, which the assemblies in the topic folders include; keep `modules` in the list.
- AsciiDoc comments, attribute lines and block anchors are stripped; `{product-title}` becomes
  "OpenShift Container Platform".
- Index two versions as two sources (`openshift-4.18`, `openshift-4.16`) with the same tag
  and the model will point out differences when both show up.

!!! tip "Air-gapped"
    Clone the repo where you have internet, copy it over and use `type: dir` with the path.

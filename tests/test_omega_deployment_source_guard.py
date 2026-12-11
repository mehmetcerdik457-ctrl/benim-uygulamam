import unittest
from scripts.omega_deployment_source_guard import check_source

SHA='a'*40
REPO='owner/repo'
RID='srv-test'
DID='dep-test'

class SourceGate(unittest.TestCase):
    def render(self, **kw):
        service={'id':RID,'repo':'https://github.com/'+REPO}
        dep={'id':DID,'status':'live','commit':{'id':SHA}}
        service.update(kw.get('service', {})); dep.update(kw.get('dep', {}))
        return check_source('render',service,dep,{'resource_id':RID,'deployment_id':DID,'repo':REPO,'sha':SHA})
    def vercel(self, **kw):
        service={'id':'prj-test','link':{'type':'github','repoId':123}}
        dep={'id':'dpl-test','project':{'id':'prj-test'},'readyState':'READY','gitSource':{'type':'github','repoId':123,'sha':SHA}}
        service.update(kw.get('service', {})); dep.update(kw.get('dep', {}))
        return check_source('vercel',service,dep,{'resource_id':'prj-test','deployment_id':'dpl-test','repo':REPO,'repo_id':123,'sha':SHA})
    def test_render_exact(self): self.assertEqual(self.render()['status'],'PASS')
    def test_render_old_sha(self): self.assertEqual(self.render(dep={'commit':{'id':'b'*40}})['reason'],'SOURCE_SHA_MISMATCH')
    def test_render_wrong_repo(self): self.assertEqual(self.render(service={'repo':'https://github.com/other/repo'})['reason'],'REPOSITORY_MISMATCH')
    def test_render_wrong_deployment(self): self.assertEqual(self.render(dep={'id':'dep-other'})['reason'],'DEPLOYMENT_ID_MISMATCH')
    def test_render_not_live(self): self.assertEqual(self.render(dep={'status':'build_failed'})['reason'],'DEPLOYMENT_NOT_READY')
    def test_vercel_exact(self): self.assertEqual(self.vercel()['status'],'PASS')
    def test_vercel_missing_source(self): self.assertEqual(self.vercel(dep={'gitSource':None})['reason'],'SOURCE_METADATA_MISSING')
    def test_vercel_wrong_repo_id(self): self.assertEqual(self.vercel(dep={'gitSource':{'type':'github','repoId':456,'sha':SHA}})['reason'],'REPOSITORY_MISMATCH')
    def test_vercel_wrong_project(self): self.assertEqual(self.vercel(dep={'project':{'id':'prj-other'}})['reason'],'RESOURCE_ID_MISMATCH')
    def test_bad_trusted_sha(self): self.assertEqual(check_source('render',{}, {}, {'sha':'x'})['reason'],'EXPECTED_CONTEXT_INVALID')
    def test_no_production_acceptance(self): self.assertIs(self.render()['production_accepted'],False)
if __name__=='__main__': unittest.main()

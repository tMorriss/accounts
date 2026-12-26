pipeline {
    agent none
    options {
        disableConcurrentBuilds()
        skipDefaultCheckout()
    }
    stages {
        stage('デプロイ') {
            when {
                beforeAgent true
                branch 'main'
                not { changeRequest() }
            }
            agent { label 'accounts-deploy' }
            steps {
                checkout scm
                sh 'bash build/jenkins.sh'
            }
        }
    }
}

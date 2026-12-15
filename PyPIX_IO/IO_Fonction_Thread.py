#/*##########################################################################
#
# The AGLAE conversion functions
#
# Copyright (c) 2025 C2RMF
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.
#
#############################################################################*/
__author__ = "Laurent Pichon - C2RMF"
__contact__ = "laurent.pichon@culture.gouv.fr"
__license__ = "MIT"
__copyright__ = "Centre de Recherche et de Restauration des Musées de France, Paris, France"


import h5py, re
import numpy as np
import sys, os
from PyQt5.QtCore import  QThread, pyqtSignal
from PyPIX_IO import EdfFile, EDFStack , ArraySave, EdfFileDataSource,DataObject,PhysicalMemory
import threading
import queue
from datetime import datetime
from time import perf_counter
from time import sleep
import configparser
import logging
from logging.handlers import RotatingFileHandler


LOG_DIR = "logs"
os.makedirs(LOG_DIR, exist_ok=True)
log_path = os.path.join(LOG_DIR, "appli.log")

# Crée le handler avec rotation
handler = RotatingFileHandler(
    log_path,
    maxBytes=10 * 1024 * 1024,  # 10 Mo max par fichier
    backupCount=10,              # Garde 10 fichiers de backup (appli.log.1 à .10)
    encoding="utf-8"
)

formatter = logging.Formatter(
    fmt='%(asctime)s | %(message)s',
    datefmt='%d/%m/%Y %H:%M:%S'
)

handler.setFormatter(formatter)

log = logging.getLogger(__name__)
log.setLevel(logging.INFO)
log.addHandler(handler)


class AGLAEfunction(object):
    _FILE_LOCK_1 = threading.Lock()
    # Sommes PIXE combinées : n° (nom via ret_adc_name) -> (ADC à sommer, ADC dont on reprend les métadonnées)
    # ADC PIXE : 0=X1, 1=X2, 2=X3, 3=X4, 4=X0
    COMBINED_PIXE = {
        134: ([0, 2, 3], 0),  # X1+X3+X4
        13:  ([0, 2], 0),     # X1+X3
        14:  ([0, 3], 0),     # X1+X4
        34:  ([2, 3], 2),     # X3+X4
    }

    def __init__(self):
        self.path = "c:/temp/toto.lst"
        self.detector = "LE0"

    @staticmethod
    def save_hdf5_antoine(filename, points_map, spectrums_list, group_name="XRF_Analysis", dataset_name="dataset"):
        try:
            assert (len(points_map) == len(spectrums_list))
        except AssertionError:
            raise (IndentationError(
                f"points_map length : {len(points_map)} and spectrum_list length : {len(spectrums_list)} do not match."))

        with h5py.File(filename, 'w') as h5file:

            data = np.zeros((3, 3, 3, len(spectrums_list[0])))

            for index, point in enumerate(points_map):
                x = point[0]
                y = point[1]
                z = point[2]
                data[x, y, z] = spectrums_list[index]

            subgroup = h5file.require_group(group_name)
            subgroup.attrs['Analysis date'] = datetime.now().strftime('%d/%m/%Y')
            subgroup.attrs['Analysis time'] = datetime.now().strftime("%H:%M:%S")
            dset = subgroup.create_dataset(dataset_name, data=data)

    @staticmethod
    def create_empty_hdf5(filename: str, data_shape, dtype=np.float64, group_name="XRF_analysis",
                          dataset_name="dataset", file_lock=_FILE_LOCK_1):
        with file_lock:
            with h5py.File(filename, 'w') as h5file:
                subgroup = h5file.require_group(group_name)
                dset = subgroup.create_dataset(dataset_name, shape=data_shape, dtype=dtype)

    @staticmethod
    def feed_existing_hdf5(filename, data, group_name="XRF_analysis", dataset_name="dataset", file_lock=_FILE_LOCK_1):

        with file_lock:
            with h5py.File(filename, 'a') as h5file:
                dset = h5file[f'{group_name}/{dataset_name}']
                dset[:] = data

    @staticmethod
    def get_dataset_data_hdf5(filename, group_name: str = "XRF_analysis", dataset_name: str = "dataset",
                              file_lock=_FILE_LOCK_1):

        with file_lock:
            with h5py.File(filename, 'r') as h5file:
                group = h5file.require_group(f'{group_name}')
                dset_data = group[f'{dataset_name}']
                np_dset_data = np.array(dset_data)

            return np_dset_data
    #
    # @staticmethod
    # def feed_spectrum(filename, spectrum: list[int], x_position: int, y_position: int, group_name="XRF_analysis",
    #                   dataset_name="dataset", file_lock=_FILE_LOCK_1) -> None:
    #     try:
    #         with file_lock:
    #             with h5py.File(filename, 'a') as h5file:
    #                 group = h5file.require_group(f'{group_name}')
    #                 dset = group[f'{dataset_name}']
    #                 dset[y_position, x_position] = spectrum
    #     except IndexError as idxerr:
    #         print(f'INDEXERROR : {x_position} or {y_position} out of range \n {idxerr}')
    #         raise IndexError(idxerr)

    @staticmethod
    def save_final_hdf5_from_tmp(save_filepath, tmp_file, channels, calibration, live_time,
                                 tmp_group_name="XRF_analysis", tmp_dataset_name="dataset"):
        with h5py.File(tmp_file, 'r') as tmp_file:
            group = tmp_file.require_group(f'{tmp_group_name}')
            dset_data = group[f'{tmp_dataset_name}']
            np_dset_data = np.array(dset_data)

        with h5py.File(save_filepath, 'w') as final_hdf5:
            mca0 = final_hdf5.require_group("mca_0")
            data = mca0.create_dataset("data", data=np_dset_data)
            chan = mca0.create_dataset("channels", data=channels)
            calib = mca0.create_dataset("calibration", data=calibration)
            ltime = mca0.create_dataset("live_time", data=live_time)

    # Ancien nommage des détecteurs (EDF) -> nommage actuel (LST)
    OLD_DETECTOR_NAMES = {"BE0": "X0", "LE0": "X0", "HE1": "X1", "HE2": "X2", "HE3": "X3", "HE4": "X4",
                          "HE10": "X10", "HE11": "X11", "HE12": "X12", "HE13": "X13"}

    @staticmethod
    def edf_detector_name(root_edf):
        """Nom du détecteur d'une série EDF : '26mai0046_BE0' -> 'X0'. Un nom hors table est gardé (RBS, GAMMA...)."""
        detector = root_edf.split("_")[-1].upper()
        return AGLAEfunction.OLD_DETECTOR_NAMES.get(detector, detector)

    @staticmethod
    def write_hdf5(mydata, Pathlst, detector,FinalHDF):

        # f = h5py.File('./Data/ReadLst_GZIP.hdf5', 'w')
        destfile = os.path.splitext(Pathlst)  # (chemin sans extension, extension)
        newdestfile = destfile[0] + ".hdf5"

        if destfile[1] == '.lst':
            newdestfile = destfile[0] + ".hdf5"
        elif destfile[1] == '.edf':

            # name = os.path.basename(destfile[0])
            # Myname = name.split('_IBA')
            # FinalHDF = Myname[0] + ".hdf5"
            newdestfile = os.path.join(os.path.dirname(Pathlst), FinalHDF)
       ##ArraySave.save3DArrayAsHDF5 (mydata,newdestfile)
        print(newdestfile)
        hdf = h5py.File(newdestfile, 'a')
        try:
            del hdf[detector]
        except:
            pass
        shape= mydata.shape
        dtype = mydata.dtype

       ###dset = f.create_dataset(detector, data=mydata, dtype='u4', compression="gzip", compression_opts=4)
        entryName = detector  # même structure que les LST : /<detecteur>/maps

        nxData = hdf.require_group(entryName)
        #grp = f.create_group("stack/" + detector)
        ##dset = NxData.create_dataset("data",shape=shape, data=mydata, dtype=dtype) #'u8') #, compression="gzip", compression_opts=4)

        dset = nxData.require_dataset('maps', data = mydata, shape=shape, dtype=dtype, compression="gzip", compression_opts=4)
        nxData.attrs["signal"] = detector
        dset.flush()
        print("HDF5 write" + detector )
        hdf.close()
   


    # @staticmethod
    # def feed_hdf5_map(mydata, Pathlst, detector, num_scan_y):
 
    #     destfile = Pathlst.split(".")
    #     newdestfile = destfile[0] + ".hdf5"
    
    #     with h5py.File(newdestfile, 'a') as h5file:
    #         #group_name = 'data' + str(num_det) + "_" + detector  # "data"
    #         group_name = detector  # "data"

    #         if num_scan_y != 0:
    #                 nxData = h5file[f'{group_name}/maps']
    #                 nxData.resize((nxData.shape[0] + mydata.shape[0],nxData.shape[1] ,nxData.shape[2]))
    #                 nxData[-mydata.shape[0]:,0:, :] = mydata
 
    #         else:
    #                 try:
    #                     del h5file[f'{group_name}']
    #                 except Exception:
    #                     pass
    #                 nxData = h5file.require_group(f'{group_name}')
    #                 dset = nxData.require_dataset('maps', data = mydata, shape =mydata.shape, dtype=np.uint32, maxshape=(None,None,None), chunks=True, compression="gzip",compression_opts=4)
    #     h5file.close()
    @staticmethod
    def binning(data, bin_x = 2, bin_y = 2, dtype=np.uint32):
        """Somme les pixels par blocs de bin_y (lignes) x bin_x (colonnes).
        data : numpy (Y, X, canaux) -> axe 0 = Y, axe 1 = X.
        Si Y ou X n'est pas divisible par le facteur, les dernières lignes/colonnes sont ignorées."""
        n_y, n_x, n_ch = data.shape
        n_y_bin, n_x_bin = n_y // bin_y, n_x // bin_x
        if n_y % bin_y or n_x % bin_x:
            log.warning("Binning X%s Y%s : taille (Y=%s, X=%s) non divisible, %s ligne(s) et %s colonne(s) ignorée(s)",
                        bin_x, bin_y, n_y, n_x, n_y % bin_y, n_x % bin_x)
        data = data[:n_y_bin * bin_y, :n_x_bin * bin_x, :]
        data_reshaped = data.reshape(n_y_bin, bin_y, n_x_bin, bin_x, n_ch)
        return data_reshaped.sum(axis=(1, 3), dtype=dtype)

    @staticmethod
    def map_hdf5_filename(path_lst, bin_x=1, bin_y=1):
        """Chemin du fichier HDF5 des cartes : 'nom.hdf5' ou 'nom_X2_Y2.hdf5' si binning."""
        root = os.path.splitext(path_lst)[0]
        if bin_x > 1 or bin_y > 1:
            return root + "_X" + str(bin_x) + "_Y" + str(bin_y) + ".hdf5"
        return root + ".hdf5"
    
    @staticmethod
    def feed_hdf5_map(mydata, Pathlst, detector, num_scan_y, bin_factor_x = 1,bin_factor_y = 1,dict_metadata_one_adc = None):
        """Ecrit (passe 0) ou ajoute (passes suivantes) la passe num_scan_y dans le dataset '<detector>/maps'.
        Si le détecteur n'a pas été écrit aux passes précédentes (aucun coup), les lignes manquantes
        sont remplies de zéros pour garder l'alignement Y."""
        if bin_factor_x > 1 or bin_factor_y > 1:
           mydata = AGLAEfunction.binning(data= mydata, bin_x= bin_factor_x, bin_y= bin_factor_y)
        newdestfile = AGLAEfunction.map_hdf5_filename(Pathlst, bin_factor_x, bin_factor_y)

        with h5py.File(newdestfile, 'a') as h5file:
            AGLAEfunction.write_map_dataset(h5file, mydata, detector, num_scan_y, dict_metadata_one_adc)

    @staticmethod
    def write_map_dataset(h5file, mydata, detector, num_scan_y, dict_metadata_one_adc=None):
        """Ecrit une passe (déjà binnée) dans '<detector>/maps' d'un fichier HDF5 déjà ouvert. Voir feed_hdf5_map."""
        if dict_metadata_one_adc is None:
            dict_metadata_one_adc = {}
        nb_rows = mydata.shape[0]
        rows_before = num_scan_y * nb_rows  # lignes déjà écrites par les passes précédentes

        group_name = detector
        dset = h5file.get(f'{group_name}/maps')

        append_ok = (num_scan_y != 0 and dset is not None
                     and dset.shape[1:] == mydata.shape[1:]
                     and dset.shape[0] <= rows_before)
        if append_ok:
            if dset.shape[0] < rows_before:
                log.warning("%s : passe(s) précédente(s) sans coups, %s ligne(s) remplie(s) de zéros",
                            detector, rows_before - dset.shape[0])
            dset.resize(rows_before + nb_rows, axis=0)  # zone ajoutée = fillvalue 0
            dset[rows_before:, :, :] = mydata
        else:
            if num_scan_y != 0:
                log.warning("%s : absent des passes 0..%s, lignes précédentes remplies de zéros",
                            detector, num_scan_y - 1)
            if group_name in h5file:
                del h5file[group_name]  # dataset d'un ancien traitement
            grp = h5file.require_group(group_name)
            dset = grp.create_dataset('maps', shape=(rows_before + nb_rows,) + mydata.shape[1:],
                                      dtype=np.uint32, maxshape=(None, None, None), chunks=True,
                                      compression="gzip", compression_opts=4, fillvalue=0)
            dset[rows_before:, :, :] = mydata
            for exp_attr in dict_metadata_one_adc:
                dset.attrs[exp_attr] = dict_metadata_one_adc[exp_attr]

    @staticmethod
    def edf_To_hdf5(edfpath, detname, parameter, FinalHDF,binx=1,biny=1):
        """Convert an indexed EDF stack to HDF5, with optional spatial binning (sum of the spectra)."""
        edfout = EdfFile.EdfFile(edfpath)
        stack = EDFStack.EDFStack()
        stack.loadIndexedStack(edfpath)
        # self.detector
        edfheader = edfout.GetHeader(0)
        edfshape = edfout.GetStaticHeader(0)
        # edfout2 = EdfFile.EdfFile(edfpath, 'rb')
        # image1 = np.zeros((int(edfshape['Dim_2']), 10, int(edfshape['Dim_1'])), 'u4')
        image1 = edfout.GetData(0)
        edfshape = edfout.GetStaticHeader(0)
        det_aglae = ["LE0", "HE1", "HE2", "HE3", "HE4", "HE10", "HE11", "HE12", "HE13", "RBS", "RBS150", "RBS135",
                     "GAMMA", "GAMMA70", "GAMMA20", "IBIL", "FORS"]
        # for det in det_aglae :
        #   if detname == det:

        data = stack.data  # (Y = fichiers EDF, X, canaux)
        if binx > 1 or biny > 1:
            # Ignore les dernieres lignes/colonnes si la taille n'est pas un multiple du binning
            size_y = data.shape[0] - data.shape[0] % biny
            size_x = data.shape[1] - data.shape[1] % binx
            if size_y == 0 or size_x == 0:
                raise ValueError(f"Binning X={binx}, Y={biny} plus grand que la carte EDF {data.shape[1]} x {data.shape[0]}")
            data = AGLAEfunction.binning(data[:size_y, :size_x, :], bin_x=binx, bin_y=biny, dtype=None)
            # Meme nom de fichier que write_hdf5_metadata
            FinalHDF = os.path.splitext(FinalHDF)[0] + "_X" + str(binx) + "_Y" + str(biny) + ".hdf5"

        AGLAEfunction.write_hdf5(data, edfpath, detname, FinalHDF)


    @staticmethod
    def write_hdf5_metadata(Path_lst, dict_glob_metadata, bin_x=1, bin_y=1):
        """Write metadata to an HDF5 file (le même fichier que les cartes)."""
        newdestfile1 = AGLAEfunction.map_hdf5_filename(Path_lst, bin_x, bin_y)

        with h5py.File(newdestfile1, 'a') as f:
            for old_group in ("Experimental parameters", "stack/detector"):
                if old_group in f:
                    del f[old_group]
            root = f['/']
            for exp_attr in dict_glob_metadata:
                root.attrs[exp_attr] = dict_glob_metadata[exp_attr]


    def write_hdf5_metadata_old(Pathfile,parametre,detname,FinalHDF):
        # f = h5py.File('./Data/ReadLst_GZIP.hdf5', 'w')
        head_tail = os.path.split(Pathfile)# Split le Path et le fichier
        destfile = head_tail[1].split(".")
        newdestfile = destfile[0] + ".hdf5"
        index_iba= destfile[0].find("_IBA_")
        index_l1 = destfile[0].find("_L1_")
        index_xrf = destfile[0].find("_XRF1_:")
        det_aglae = ["X0", "X1", "X2", "X3", "X4", "X10", "X11","X12","X13","RBS","RBS150","RBS135","GAMMA","GAMMA70","GAMMA20","IBIL","FORS"]
        iba_para = False

        for det1 in det_aglae:
            if detname == det1:
                iba_para = True


     #   if index_l1 > 0:
      #  elif index_xrf > 0:



        if destfile[1] == 'lst':
            newdestfile = destfile[0] + ".hdf5"
        

        newdestfile1 =  os.path.join(head_tail[0] , FinalHDF)

        # print(newdestfile)
        try:
            f = h5py.File(newdestfile1, 'a')

        except:
             f = h5py.File(newdestfile1, 'w')
        try:
            del f["parametres"]
        except:
            pass
        try:
            del f["stack/detector"]
        except:
            pass

        if iba_para == True:
            grp = f.create_group("parametres")
            grp.attrs["Date"] = parametre[0]
            grp.attrs["Projet"] = parametre[1]
            grp.attrs["Objet"] = parametre[2]
            grp.attrs["Particule"] = parametre[8]
            grp.attrs["Beam energy"] = parametre[9]
            grp.attrs["Map size X/Y (um)"] = '{} x {}'.format(parametre[3], parametre[4])
            grp.attrs["Pixel size X/Y (um)"] = "{} x {} ".format(parametre[5], parametre[6])
            grp.attrs["Pen size (um)"] = "{} ".format(parametre[7])
            #(\u03BC) code mu
            grp.attrs["Detector filter"] = "X0:{}, X1:{}, X2:{}, X3:{}, X4:{}".format(parametre[10], parametre[11],
                                                                                       parametre[12], parametre[13],
                                                                                       parametre[14])
            #print("HDF5 MetaData write")
        else:
        
            grp = f.create_group("parametres")
            grp.attrs["Date"] = parametre[0]
            grp.attrs["Objet"] = parametre[1]

        f.close()


    def finalhdf5(Pathfile,detname):
        head_tail = os.path.split(Pathfile)  # Split le Path et le fichier
        destfile = os.path.splitext(head_tail[1])  # (nom sans extension, extension)
        newdestfile = destfile[0] + ".hdf5"
        index_iba = destfile[0].find("_IBA_")
        index_l1 = destfile[0].find("_L1_")
        index_xrf = destfile[0].find("_XRF1_:")
        det_aglae = ["LE0", "HE1", "HE2", "HE3", "HE4", "HE10", "HE11", "HE12", "HE13", "RBS", "RBS150", "RBS135",
                     "GAMMA", "GAMMA70", "GAMMA20", "IBIL", "FORS"]
        iba_para = False

        for det1 in det_aglae:
            if detname == det1:
                iba_para = True

        #   if index_l1 > 0:
        #  elif index_xrf > 0:
        Myname = []
        if destfile[1] == '.lst':
            newdestfile = destfile[0] + ".hdf5"
        elif destfile[1] == '.edf':
            # n = len(destfile[0])
            name = os.path.basename(destfile[0])
            if index_iba > 0:
                Myname = name.split('_IBA')
                FinalHDF = Myname[0] + ".hdf5"
            else:
                Myname = name.split('_')
                FinalHDF = Myname[0] + "_" + Myname[1] + ".hdf5"

        return FinalHDF

    def write_edf(self):
        image = np.zeros((10, 10, 2048), 'u4')
        image1 = np.zeros((10, 10, 2048), 'u4')
        #         GetData(self, Index, DataType="", Pos=None, Size=None):

        ddict = {}
        ddict['MCA a'] = "6.4"
        ddict['MCA b'] = "1"
        ddict['MCA c'] = "O"
        edfout = EdfFile.EdfFile("../test.edf")
        image = self.open_spe()
        edfout.WriteImage(ddict, image, Append=0)
        edfout2 = EdfFile.EdfFile("../test.edf", 'rb')
        image1 = edfout2.GetData(0)
        edfout1 = EdfFile.EdfFile("../test_read_write.edf", 'wb')
        edfout1.WriteImage(ddict, image1, Append=0)


    def listedfinfolder(edfpath):
        edfout = EdfFile.EdfFile(edfpath)



    def open_spe(self):
        """Ouvre un fichier PIXE
         Creation d'un fichier HDF5 avec les metadata issu du fichier X0
         contenant les data de la carto
         le spectre global de la carto

         """

        f = h5py.File('./myfile_GZIP.hdf5', 'w')
        #  dset1 = f.create_dataset("default", (100,),compression="gzip", compression_opts=9)
        # d1 = np.random.random(size=(1000, 20))

        mydata = np.zeros((10, 10, 2048), 'u4')  # numpy.array(10,2048)

        with open("c:\\temp\\toto.x0", "r") as File_Spectre:
            header1 = File_Spectre.readline()
            header1 = File_Spectre.readline()

            listpara = header1.split(",")
            listpara1 = listpara[0].split(" ")

            grp = f.create_group("parametres")
            grp.attrs["Particule"] = listpara[8]
            grp.attrs["Map size"] = 'X:{} x Y:{} (\u03BCm)'.format(listpara[1], listpara[2])
            grp.attrs["Pixel size"] = "X:{} x Y:{} (\u03BCm)".format(listpara[1], listpara[2])
            grp.attrs["Detector filter"] = "LE0:{} HE1:{} HE2:{} HE3:{} HE4:{}".format(listpara[10], listpara[11],
                                                                                       listpara[12], listpara[13],
                                                                                       listpara[14])
            grp.attrs["dim1"] = 10

            data_spectre = File_Spectre.readlines()
            grp.attrs["dim2"] = len(data_spectre)
            x = np.arange(0, 2048, 1)

            x = x * (40 / 2048) + 0.5
            y = [int(i) for i in data_spectre]
            t = 10 * (np.random.rand(1) / 10)
            j = 0
            LE0 = np.array(y)

            while j < 3:  # Creation d'un tableau J,I de numpy pour ecriture dans HDF5 et EDF
                i = 0
                while i < 10:
                    new_y = y * (np.random.rand(1) / 100)
                    new_y = np.array(new_y, dtype='u8')
                    # y = val + val * (np.random.random() / 10)
                    mydata[j, i] = new_y
                    i += 1
                j += 1
            # mydata = np.array(y)
        dset = f.create_dataset("Data", data=mydata, dtype='u4', compression="gzip", compression_opts=9)
        dset.write_direct(mydata)
        dset2 = f.create_dataset("Total spectra LE0", data=LE0, dtype='u4', compression="gzip", compression_opts=9)
        dset2.write_direct(LE0)
        dset3 = f.create_dataset("Parametres", data=listpara, compression="gzip", compression_opts=9)
        dset3.write_direct(listpara)

        f.close()
        return mydata

    def open_hdf5(self):
        f = h5py.File('./myfile_No_GZIP.hdf5', 'r')
        # grp = f.create_group("parametres")
        cle = f.keys()
        for lescles in cle:
            i = +1

        par = f.require_group("parametres")
        par1 = par.attrs['Particule']
        dim1 = par.attrs['dim1']
        dim2 = par.attrs['dim2']
        spe = np.zeros((10, 10, 2048), 'u4')
        spe = f.get("data")

    #  dset = f.create_dataset("dset", (dim1,dim2), dtype='u8')
    #  arr = numpy.zeros((dim1,dim2), dtype='u8')
    #  dset.read_direct(arr) #, numpy.s_[0:10], numpy.s_[50:60])

    def open_header_edf(pathedf):
        import os
        # pathlst = "E:/21mai0106.lst"
        tmpheader = ""
        para2 = ""
        header1 = list()
        sizeX = 1
        sizeY = 1
        head_tail = os.path.split(pathedf)  # Split le Path et le fichier
        root_text = os.path.splitext(head_tail[1]) # Split le fichier et ext

        datainname = root_text[0].split("_")
        if len(datainname) > 4:
            dateacq = datainname[0]
            objetacq = datainname[2]
            projetacq = datainname[3]
        else:
            dateacq = datainname[0]
            objetacq = datainname[1]
            projetacq = "?"

        header1.append(dateacq)
        header1.append(objetacq)
        header1.append(projetacq)
        file_lst = open(pathedf, "rt",)
        file_lst.close()

        with open(pathedf, "rt", errors='ignore') as file_lst:
            import os
            size_lst = os.path.getsize(pathedf)

            while "   }" not in str(tmpheader) :
                try:
                    tmpheader = file_lst.readline()
                except UnicodeEncodeError:
                    pass

                            # Map size:1280,1280,64,64,0,2564,100000_
                if "COMMENTS =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' / ')
                    for newwpara in para:
                        para1 = str.split(newwpara, sep="= ")
                        header1.append(para1[1])
                    #regex = re.compile("[0-9]+\.[0-9]+")
                    #MyResultat = re.findall('\d',tmpheader)
                    #m = Matcher()

                    #MyResultat = matcher
                    #for newwpara in para:
                     #   header1.append(newwpara)
                if "DataType =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])

                if "Dim_1 =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])
                if "Dim_2 =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])
                if "MCA a =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])
                if "MCA b =" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])
                if "Size = " in str(tmpheader):
                    para = str.split(str(tmpheader), sep=' = ')
                    para = str.split(para[1], sep=' ;')
                    header1.append(para[0])
                    # header1.append(tmpheader)

        if len(header1) < 20:
            for i in range(7):
                header1.append("?")

        return header1

    @staticmethod
    def open_header_lst(pathlst:str):
        """Open the header of a .lst file and extract metadata."""
        import os
        # pathlst = "E:/21mai0106.lst"
        tmpheader = ""
        para2 = ""
        header1 = list()
                
        indexadc = -1
        adc_readed = np.array([0,0,0,0,0,0,0,0,0,0,0,0],dtype=bool)
        head_tail = os.path.split(pathlst)  # Split le Path et le fichier
        root_text = os.path.splitext(head_tail[1])  # Split le fichier et ext
        dict_adc_metadata_arr = [{} for _ in range(20)]  # un dict distinct par ADC (np.full partagerait le même dict)
        dict_metadata_global = {}
        dict_metadata= {}
        toto = []
        end_adc = False
                
        datainname = root_text[0].split("_")
        if len(datainname) > 4:
            dateacq = datainname[0]
            num_analyse = datainname[1]
            objetacq = datainname[2]
            projetacq = datainname[3]
        else:
            dateacq = "?"
            objetacq = "?"
            projetacq = "?"

        t =0
        det_aglae = ["X0", "X1", "X3", "X4", "X10", "X11", "X12", "X13", "RBS", "RBS150", "RBS135",
                     "GAMMA", "GAMMA70", "GAMMA20", "IBIL", "FORS"]
        
        with open(pathlst, "r",errors='ignore') as file_lst:
            import os
            size_lst = os.path.getsize(pathlst)
            fin_header =False
            while fin_header ==False: 
                tmpheader = file_lst.readline()
                t+=1
                if t == 495:
                     t=t
                else:
                    t=t           
                # Map size:1280,1280,64,64,0,2564,100000_
                if "[ORS" in str.upper(tmpheader) or "[MAP" in str.upper(tmpheader): # Fin lecture ADC
                    end_adc = True


                if "[ADC" in str.upper(tmpheader): # Read metadata ADC1
                   mynumero = re.search(r'\[ADC(\d+)\]', tmpheader) #re.search(r'[ADC(\d+)]', tmpheader) 
                   indexadc = int(mynumero.group(1)) -1
                   dict_metadata.clear() #dict_metadata_arr[indexadc]
                   idx_metadata = 0
                   adc_readed[indexadc] = 1
            
                if indexadc == 0 and "REPORT-FILE from  written" in str(tmpheader): 
                    para = str.split(str(tmpheader), sep='written')
                    dict_metadata_global["timestamp"]= AGLAEfunction.clean_text(para[1])

                if "cmline1=" in str(tmpheader): # Nom detecteur
                    para = str.split(str(tmpheader), sep='=')
                    text_adc_name = AGLAEfunction.clean_text(para[1])
                    text_adc_name= text_adc_name.upper()
                    if text_adc_name in det_aglae:
                        dict_metadata["adc name"]= text_adc_name
                    else:
                        dict_metadata["adc name"]= "det. OFF"
                    

                    
#cmline2= detector:SDD Ketek ,dia:50mm2 ,window:4um Be, S/N:xxxxx, Angle:50° 
#cmline2= detector:pips ,dia:50mm2 ,window:4um Be, S/N:xxxxx, Angle:50° 

                if "DET:" in str.upper(tmpheader): # Info detecteur
                    para = str.split(str(tmpheader), sep='=')
                    para2 = str.split(para[1], sep=',') # 
                    par_det= str.split(para2[0], sep=':')
                    for i, text in enumerate(para2):
                        text = AGLAEfunction.clean_text(text)
                        text2 = str.split(text, sep=':')[1]
                        if "DET:" in str.upper(text):
                            dict_metadata["det. type"] = str.split(text, sep=':')[1]
                        if "AREA:" in str.upper(text):
                            dict_metadata["det. active area"]= str.split(text, sep=':')[1]
                        if "TCK:" in str.upper(text):
                            dict_metadata["det. thickness"] =str.split(text, sep=':')[1]
                        if "WIN:" in str.upper(text):
                            dict_metadata["det. entrance window"] =str.split(text, sep=':')[1]
                        if "ANGLE:"in str.upper(text) :
                            dict_metadata["det. angle"] =str.split(text, sep=':')[1]
                        if  "S/N:" in str.upper(text): 
                            dict_metadata["det. S/N"] =str.split(text, sep=':')[1]
                
                if "FILTER:" in str.upper(tmpheader): 
                    para = str.split(str(tmpheader), sep='=')
                    para2 = str.split(para[1], sep=',')
                    #para = str.split(str(tmpheader), sep=':')
                    #text = AGLAEFile.clean_text(para[1])  #remplace µ par u et supprime \\r\\n
                    for i, text in enumerate(para2):
                        text = AGLAEfunction.clean_text(text)
                        #dict_metadata["filter"] =text
                        if "WIN:" in str.upper(text):
                            dict_metadata["det. entrance window"] =str.split(text, sep=':')[1]
                        if "ANGLE:"in str.upper(text) :
                            dict_metadata["det. angle"] =str.split(text, sep=':')[1]
                        if "FILTER:"in str.upper(text) :
                            dict_metadata["det. filter"] =str.split(text, sep=':')[1]
                        if  "S/N:" in str.upper(text): 
                            dict_metadata["det. S/N"] =str.split(text, sep=':')[1]

                if "CALIBRATION:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])
                    dict_metadata["calibration"] = text

                if "INSTITUTION:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])  #remplace µ par u et supprime \\r\\n
                    dict_metadata_global["institution"] = text

                if "SAMP. INFO:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])
                    dict_metadata_global["analyse description"] = text

                if "REF ANALYSE:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])
                   # if "STANDARD:" in str.upper(text): #if text == "satndar":
                    dict_metadata_global["ref. analyse"] = text
                   # else:
                    #    dict_metadata_global["ref. object"] = text
                        

                if "USERNAME:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])  
                    dict_metadata_global["username"] =text

                if "PRJ EUPHROSYNE:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])  
                    dict_metadata_global["prj euphrosyne"] =text

                if "OBJ EUPHROSYNE:" in str.upper(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    text = AGLAEfunction.clean_text(para[1])  
                    dict_metadata_global["obj euphrosyne"] =text
                    if str.upper (text) == "STANDARD":
                        dict_metadata_global["target type"] = "standard"
                    else:
                        dict_metadata_global["target type"] = "object"


                if "MAP SIZE:" in str.upper(tmpheader):
                    para2 = str.split(str(tmpheader), sep=':')
                    para2 = str.split(para2[1], sep=",")
                    map_info = ["map size x (um)","map size y (um)","pixel size x (um)","pixel size y (um)","pen size (um)","dose/column","dose" ]
                    for i, text in enumerate(para2): 
                        text = AGLAEfunction.clean_text(text)
                        para2[i] = text
                        dict_metadata_global[map_info[i]] = text
                        
    #cmline7= calibration: MCA a= 1, MCA b= 1, MCA c= 0
              
                #cmline9= Exp.Info:Proton , 2976 keV        
                if "EXP.INFO" in str.upper(tmpheader): 
                    para2 = str.split(str(tmpheader), sep=':')
                    para2 = str.split(para2[1], sep=",")
                    para2 = para2[0:2]
                    beam_info = ["particle", "beam energy"]

                    for i, text in enumerate(para2): 
                        text = AGLAEfunction.clean_text(text)
                        dict_metadata_global[beam_info[i]] = text
                                     
             
                
                if np.any(adc_readed) == True and end_adc == False:
                    dict_adc_metadata_arr[indexadc] = dict_metadata.copy()
                    
                
                #toto.append(dict_metadata.copy())
                
                fin_header = '[LISTDATA]' in str.upper(tmpheader) or t > 5000
                # header1.append(tmpheader)
        # Info IBIL en constant
        dict_metadata= {}
        dict_metadata["spectro name"] = "IBIL"
        dict_metadata["calibration"] = "MCA a= 0.801, MCA b= 189.0, MCA c= 0"
        dict_metadata["spectro. S/N"]= "unknown"
        dict_metadata["spectro. angle"] = "45"
        dict_metadata["spectro. slit size"] = "100 um"
        dict_metadata["fiber diameter"] = "1000 um"
        dict_metadata["fiber S/N"] = "unknown"
        dict_metadata["spectro. type"] = "QE65000 Ocean Optics"
        dict_adc_metadata_arr[12] = dict_metadata.copy() # GAMMA
        return dict_adc_metadata_arr,dict_metadata_global
    

    def open_header_lst_simple(pathlst):
        import os
        # pathlst = "E:/21mai0106.lst"
        tmpheader = ""
        para2 = ""
        header1 = list()
        sizeX = 1
        sizeY = 1
        head_tail = os.path.split(pathlst)  # Split le Path et le fichier
        root_text = os.path.splitext(head_tail[1])  # Split le fichier et ext

        datainname = root_text[0].split("_")
        if len(datainname) > 4:
            dateacq = datainname[0]
            objetacq = datainname[2]
            projetacq = datainname[3]
        else:
            dateacq = "?"
            objetacq = "?"
            projetacq = "?"

        header1.append(dateacq)
        header1.append(objetacq)
        header1.append(projetacq)
        t =0    
        with open(pathlst, "rb") as file_lst:
            import os
            size_lst = os.path.getsize(pathlst)
            fin_header =False
            while fin_header ==False: # != b'[LISTDATA]\r\n' or tmpheader != b'[LISTDATA]\n':
                tmpheader = file_lst.readline()
                t+=1
                if t == 615:
                     t=t
                else:
                    t=t           
                # Map size:1280,1280,64,64,0,2564,100000_
                if "Map size" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    para = str.split(para[1], sep=",")
                    for newwpara in para:
                        newwpara = newwpara.replace("\\n", '')
                        newwpara = newwpara.replace("'", '')
                        if len(header1) < 8:
                            header1.append(newwpara)
                        

                if "Exp.Info" in str(tmpheader):
                    para2 = str.split(str(tmpheader), sep=':')
                    para2 = str.split(para2[1], sep=",")

                    for i, text in enumerate(para2):  # remplace le code \\xb5 mu par la lettre u pour um
                        text = text.replace("\\xb5", 'u')
                        text = text.replace("\\r\\n", '')
                        text = text.replace("\\", 'jj')
                        para2[i] = text
                        header1.append(text)

                    para = para + para2
                fin_header = tmpheader == b'[LISTDATA]\r\n' or tmpheader == b'[LISTDATA]\n' or t > 5000
                # header1.append(tmpheader)
        if len(para2) == 0:
            for i in range(7):
                header1.append("?")

        return header1
    
    @staticmethod
    def clean_text(text):
        """Nettoie le texte en remplaçant les caractères spéciaux et en supprimant les retours à la ligne."""
        text = text.replace("\\xb5", 'u')
        text = text.replace("\r\n", '')
        text = text.replace('\n', '')
        text = text.replace("\\", 'jj')
        text = text.strip()
                        
        return text
    
    @staticmethod    
    def resource_path(relative_path):
        """Obtenir le chemin absolu vers une ressource, fonctionne pour dev et build PyInstaller"""
        # try:
        #     base_path = sys._MEIPASS
        # except AttributeError:
        #     base_path = os.path.abspath(".")

        base_path = os.path.abspath(".")
        return os.path.join(base_path, relative_path)

    @staticmethod    
    def read_cfg_adc(path=None):
        """Lit config_lst2hdf5.ini.
        Renvoie (nb de canaux par famille, config MPAWIN {n° ADC: nom}).
        Pour les cartes, seuls [NB_CHANNEL] et les ADC COORD_X / COORD_Y de [CFG_MPAWIN] sont utilisés :
        les détecteurs extraits sont déduits des données du LST, les sommes combinées sont dans
        AGLAEfunction.COMBINED_PIXE.
        Une section absente est remplacée par les valeurs par défaut (avec un avertissement)."""
        defaults = {
            'NB_CHANNEL': {"pixe": "2048", "rbs": "512", "gamma20": "2048", "gamma70": "2048"},
            'CFG_MPAWIN': {"0": "X1", "1": "X2", "2": "X3", "3": "X4", "4": "X0", "5": "OFF", "6": "RBS135",
                           "7": "RBS150", "8": "Coord_X", "9": "Coord_Y", "10": "GAMMA20", "11": "GAMMA70"},
        }
        if not path: path = 'config_lst2hdf5.ini'
        config = configparser.ConfigParser()
        if not config.read(AGLAEfunction.resource_path(path), encoding="utf-8"):
            log.warning("Fichier de configuration %s introuvable : valeurs par défaut utilisées", path)

        sections = {}
        for section_name, default in defaults.items():
            if config.has_section(section_name):
                sections[section_name] = dict(default, **dict(config[section_name].items()))
            else:
                log.warning("Section [%s] absente de %s : valeurs par défaut %s", section_name, path, default)
                sections[section_name] = dict(default)
        for section_name, values in sections.items():
            print(f"[{section_name}] {values}")

        dict_channel_adc = sections['NB_CHANNEL']
        dict_config_mpawin_adc = sections['CFG_MPAWIN']
        return dict_channel_adc, dict_config_mpawin_adc
    
    # ------------------------------------------------------------------------------------------------
    # Décodage LST événement par événement (vectorisé NumPy)
    # ------------------------------------------------------------------------------------------------
    # Format d'un événement dans les données binaires (mots de 16 bits, 0xFFFF ignorés) :
    #   [mot ADC : 1 bit par ADC présent] [0x8000] [valeur de l'ADC de plus petit bit] ... [valeur du plus grand bit]
    # La valeur de l'ADC b est à : position(0x8000) + nb de bits actifs du mot ADC parmi les bits 0..b
    # Chaque événement porte ses propres X (COORD_X) et Y (COORD_Y) : pas besoin de chercher les colonnes.

    LST_CHUNK_WORDS = 16_000_000      # mots de 16 bits lus à chaque bloc (32 Mo, nb pair : garde l'alignement 32 bits)
    # Top d'horloge MPAWIN (1 par seconde) : mot de 32 bits [mot bas >= 0xF000][0x4000], aligné sur 32 bits.
    # Leur nombre donne le temps réel d'acquisition (le LST ne contient pas le live time).
    TIMER_WORD = 0x4000
    PASS_SWITCH_MIN_EVENTS = 1000     # nb d'événements de la passe suivante pour valider un changement de passe
    # ADC extractibles -> famille (donne le nb de canaux via [NB_CHANNEL] du .ini).
    # Un ADC est extrait s'il a des événements dans le LST (le OFF du .ini n'est plus utilisé).
    ADC_FAMILY = {0: "pixe", 1: "pixe", 2: "pixe", 3: "pixe", 4: "pixe",   # X1, X2, X3, X4, X0
                  5: "rbs", 6: "rbs", 7: "rbs",                           # RBS, RBS135, RBS150
                  10: "gamma20", 11: "gamma70"}
    _POPCOUNT16 = np.array([bin(i).count("1") for i in range(1 << 16)], dtype=np.int64)

    @staticmethod
    def read_lst_data_offset(path_lst):
        """Position (en octets) du début des données binaires, juste après la ligne [LISTDATA]."""
        with open(path_lst, "rb") as f:
            for _ in range(5000):
                line = f.readline()
                if not line:
                    break
                if line.strip().upper() == b"[LISTDATA]":
                    return f.tell()
        raise ValueError(f"[LISTDATA] introuvable dans {path_lst}")

    @staticmethod
    def accumulate_events(d, s, mask, x, y, adc_cube, adc_nch, cube_shape, adc_counts):
        """Ajoute les événements (une seule passe) dans les cubes (Y, X, canaux) de chaque ADC.
        d : données ; s : position des 0x8000 ; mask : mot ADC ; x, y : indices dans le cube (déjà binnés).
        adc_nch : ADC extractibles -> nb de canaux. Le cube d'un ADC est créé à son premier événement.
        adc_counts : nb d'événements par ADC (mis à jour)."""
        if len(mask) == 0:
            return
        popcount = AGLAEfunction._POPCOUNT16
        bits_presents = int(np.bitwise_or.reduce(mask))
        for adc, nch in adc_nch.items():
            if not (bits_presents >> adc) & 1:
                continue
            has = ((mask >> adc) & 1).astype(bool)
            adc_counts[adc] = adc_counts.get(adc, 0) + int(has.sum())
            cube = adc_cube.get(adc)
            if cube is None:
                cube = adc_cube[adc] = np.zeros(cube_shape + (nch,), dtype=np.uint32)
            n_cols = cube.shape[1]
            pos = s[has] + popcount[mask[has] & ((2 << adc) - 1)]
            ch = d[pos].astype(np.int64) & (nch - 1)
            keep = ch != 0  # canal 0 ignoré (comme l'ancien code)
            lin = (y[has][keep] * n_cols + x[has][keep]) * nch + ch[keep]
            flat = cube.reshape(-1)
            np.add(flat, np.bincount(lin, minlength=flat.size), out=flat, casting="unsafe")

    @staticmethod
    def extract_lst_vector(path_lst:str, dict_para_global:dict,_dict_adc_metadata_arr:dict,bin_x:int=1,bin_y:int=1,progress_callback=None):
        """Lit le LST et écrit les cartes (Y, X, canaux) de chaque ADC dans le HDF5, passe par passe.

        - Les données sont lues par blocs ; le dernier événement d'un bloc (peut-être incomplet) est relu au bloc suivant.
        - Chaque événement est placé dans le pixel donné par ses propres X / Y (sens de balayage indifférent).
        - Evénements rejetés : X ou Y hors carte, Y d'une passe déjà écrite, pics isolés de Y vers une passe future.
        - Changement de passe : quand les événements suivants restent dans une passe supérieure
          (au moins PASS_SWITCH_MIN_EVENTS), la passe courante est écrite dans le HDF5.
        - progress_callback(pourcentage) est appelé après chaque bloc lu (barre de progression du GUI).
        """
        t_start = perf_counter()
        log.info("start reading lst file : %s ", path_lst)
        _dict_channel_adc,_dict_config_mpawin_adc = AGLAEfunction.read_cfg_adc(AGLAEfunction.resource_path("config_lst2hdf5.ini"))
        log.info("adc channel config readed : %s ",_dict_channel_adc)

        # Le .ini ne sert qu'à trouver les ADC des coordonnées ; les détecteurs sont déduits des données
        ADC_X = ADC_Y = None
        for key, value in _dict_config_mpawin_adc.items():
            if str.upper(value) == "COORD_X":
                ADC_X = int(key)
            elif str.upper(value) == "COORD_Y":
                ADC_Y = int(key)
        if ADC_X is None or ADC_Y is None:
            raise ValueError("COORD_X et COORD_Y doivent être définis dans [CFG_MPAWIN]")

        # --- Géométrie de la carto
        sizeX = int(int(dict_para_global['map size x (um)']) / int(dict_para_global['pixel size x (um)']))
        sizeY = int(int(dict_para_global['map size y (um)']) / int(dict_para_global['pixel size y (um)']))
        pensize = int(dict_para_global["pen size (um)"])
        if pensize > 0:
            nb_pass_y = max(1, int(sizeY / (pensize / int(dict_para_global["pixel size y (um)"]))))
        else:
            nb_pass_y = 1
        nb_column = int(sizeY / nb_pass_y)   # nb de lignes Y par passe
        print("map size = ", sizeX, "x", sizeY, " passes:", nb_pass_y, " lignes/passe:", nb_column)
        log.info(" Map size X : %s, Map size Y : %s, passes : %s, lignes/passe : %s", sizeX, sizeY, nb_pass_y, nb_column)

        # --- Cubes d'une passe, directement binnés : (lignes/bin_y, colonnes/bin_x, canaux)
        # Lignes / colonnes en trop si non divisible : ignorées (comme la fonction binning)
        bin_x, bin_y = max(1, int(bin_x)), max(1, int(bin_y))
        rows_bin, cols_bin = nb_column // bin_y, sizeX // bin_x
        if rows_bin == 0 or cols_bin == 0:
            raise ValueError(f"Binning X={bin_x}, Y={bin_y} trop grand : {sizeX} colonnes et {nb_column} ligne(s) par passe")
        if nb_column % bin_y or sizeX % bin_x:
            log.warning("Binning X%s Y%s : %s ligne(s)/passe et %s colonne(s) ignorée(s) (non divisible)",
                        bin_x, bin_y, nb_column % bin_y, sizeX % bin_x)
        nb_canaux = {"pixe": int(_dict_channel_adc['pixe']), "rbs": int(_dict_channel_adc['rbs']),
                     "gamma20": int(_dict_channel_adc['gamma20']), "gamma70": int(_dict_channel_adc['gamma70'])}

        # ADC extractibles (hors coordonnées) -> nb de canaux
        adc_nch = {adc: nb_canaux[famille] for adc, famille in AGLAEfunction.ADC_FAMILY.items()
                   if adc not in (ADC_X, ADC_Y)}
        adc_cube = {}     # ADC -> cube de la passe, créé au premier événement de l'ADC
        adc_counts = {}   # ADC -> nb d'événements
        bits_vus = 0      # tous les bits ADC rencontrés dans le fichier

        detectors_written = set()  # détecteurs déjà écrits (écrits ensuite à chaque passe, même à zéro)
        combined_actifs = []       # sommes combinées retenues (décidé à la 1re passe écrite)
        path_hdf5 = AGLAEfunction.map_hdf5_filename(path_lst, bin_x, bin_y)
        h5out = h5py.File(path_hdf5, 'a')   # ouvert une seule fois pour toute l'extraction

        def write_cubes(num_pass, cubes):
            """Ecrit une passe (cubes + sommes PIXE combinées) dans le HDF5. Exécuté dans le thread d'écriture."""
            def write(detector, data, metadata):
                if detector in detectors_written or data.any():
                    AGLAEfunction.write_map_dataset(h5out, data, detector, num_pass, metadata)
                    detectors_written.add(detector)

            if not detectors_written and not combined_actifs:
                # 1re passe écrite : une somme combinée n'est gardée que si TOUS ses détecteurs ont des données
                actifs = {adc for adc, cube in cubes.items() if cube.any()}
                for num_det, (indices, _) in AGLAEfunction.COMBINED_PIXE.items():
                    if all(i in actifs for i in indices):
                        combined_actifs.append(num_det)
                    else:
                        log.info("Somme %s non écrite : détecteur(s) %s sans données", ret_adc_name(num_det),
                                 [ret_adc_name(i) for i in indices if i not in actifs])

            for adc, cube in cubes.items():
                write(ret_adc_name(adc), cube, _dict_adc_metadata_arr[adc])
            for num_det in combined_actifs:
                indices, idx_meta = AGLAEfunction.COMBINED_PIXE[num_det]
                parts = [cubes[i] for i in indices]
                data = parts[0].copy()
                for part in parts[1:]:
                    data += part
                write(ret_adc_name(num_det), data, _dict_adc_metadata_arr[idx_meta])

        # Thread d'écriture : la compression HDF5 d'une passe se fait pendant le décodage de la suivante.
        # File limitée à 1 passe en attente (mémoire bornée) ; seul ce thread utilise h5out.
        write_queue = queue.Queue(maxsize=1)
        writer_errors = []

        def writer():
            while True:
                item = write_queue.get()
                if item is None:
                    return
                if writer_errors:
                    continue   # après une erreur : on vide la file sans écrire
                try:
                    write_cubes(*item)
                except Exception as e:
                    log.exception("Erreur d'écriture HDF5 (passe %s)", item[0])
                    writer_errors.append(e)

        writer_thread = threading.Thread(target=writer, name="hdf5-writer", daemon=True)

        def write_pass(num_pass):
            """Envoie la passe au thread d'écriture et repart avec des cubes vides."""
            if writer_errors:
                raise writer_errors[0]
            write_queue.put((num_pass, dict(adc_cube)))
            for adc in adc_cube:
                adc_cube[adc] = np.zeros_like(adc_cube[adc])

        # --- Lecture des données
        popcount = AGLAEfunction._POPCOUNT16
        max_x = ret_range_bytes(sizeX - 1)
        max_y = ret_range_bytes(sizeY - 1)
        chunk_words = AGLAEfunction.LST_CHUNK_WORDS
        data_offset = AGLAEfunction.read_lst_data_offset(path_lst)
        size_data = max(1, os.path.getsize(path_lst) - data_offset)

        cur_pass = 0
        nb_read = 0
        n_evt = n_evt_out = n_evt_rejected = 0
        n_ticks = 0       # tops d'horloge (secondes)
        carry = np.empty(0, dtype=np.uint16)
        print(f"1 // {nb_pass_y}")

        with h5out, open(path_lst, "rb") as file_lst:   # h5out fermé à la fin, même en cas d'erreur
            writer_thread.start()
            try:
                file_lst.seek(data_offset)
                fin = False
                while not fin and cur_pass < nb_pass_y:
                    raw = np.fromfile(file_lst, dtype=np.uint16, count=chunk_words)
                    nb_read += 2 * len(raw)
                    if progress_callback is not None:
                        progress_callback(min(100, int(nb_read / size_data * 100)))
                    fin = len(raw) < chunk_words
                    pairs = raw[:len(raw) // 2 * 2]   # bloc pair -> mots bas aux index pairs, hauts aux impairs
                    n_ticks += int(np.count_nonzero((pairs[1::2] == AGLAEfunction.TIMER_WORD) & (pairs[0::2] >= 0xF000)))
                    d = np.concatenate((carry, raw[raw != 0xFFFF]))
                    carry = np.empty(0, dtype=np.uint16)

                    # Repère les événements : mot ADC juste avant chaque 0x8000
                    s = np.flatnonzero(d == 0x8000)
                    s = s[s > 0]
                    if not fin and len(s):
                        carry = d[s[-1] - 1:]   # dernier événement peut-être incomplet -> relu au bloc suivant
                        s = s[:-1]
                    mask = d[s - 1].astype(np.int64)
                    complete = s + popcount[mask] < len(d)
                    has_xy = ((mask >> ADC_X) & 1).astype(bool) & ((mask >> ADC_Y) & 1).astype(bool)
                    s, mask = s[complete & has_xy], mask[complete & has_xy]
                    if len(mask):
                        bits_vus |= int(np.bitwise_or.reduce(mask))

                    # Coordonnées de chaque événement
                    x = d[s + popcount[mask & ((2 << ADC_X) - 1)]].astype(np.int64) & max_x
                    y = d[s + popcount[mask & ((2 << ADC_Y) - 1)]].astype(np.int64) & max_y
                    in_map = (x < sizeX) & (y < nb_pass_y * nb_column)
                    n_evt += len(s)
                    n_evt_out += int((~in_map).sum())
                    s, mask, x, y = s[in_map], mask[in_map], x[in_map], y[in_map]
                    p = y // nb_column   # passe de chaque événement

                    # Découpe le bloc par passe (les événements sont dans l'ordre du balayage)
                    i0 = 0
                    while True:
                        pe = p[i0:]
                        # Point de changement de passe T : sépare au mieux "passe courante avant T" et
                        # "passe supérieure à partir de T". Un événement isolé (Y aberrant ou en retard),
                        # d'un côté comme de l'autre, ne déplace pas T.
                        is_cur = pe == cur_pass
                        is_ahead = pe > cur_pass
                        n_ahead = int(is_ahead.sum())
                        if n_ahead == 0:
                            T = len(pe)
                        else:
                            c_cur = np.concatenate(([0], np.cumsum(is_cur)))       # nb passe courante avant T
                            c_ahead = np.concatenate(([0], np.cumsum(is_ahead)))   # nb passe supérieure avant T
                            T = int(np.argmax(c_cur + (n_ahead - c_ahead)))

                        seg = slice(i0, i0 + T)
                        in_pass = p[seg] == cur_pass
                        n_evt_rejected += int((~in_pass).sum())
                        # Coordonnées binnées dans la passe ; hors cube = lignes/colonnes ignorées par le binning
                        xb = x[seg][in_pass] // bin_x
                        yb = (y[seg][in_pass] - cur_pass * nb_column) // bin_y
                        in_cube = (xb < cols_bin) & (yb < rows_bin)
                        AGLAEfunction.accumulate_events(d, s[seg][in_pass][in_cube], mask[seg][in_pass][in_cube],
                                                        xb[in_cube], yb[in_cube], adc_cube, adc_nch,
                                                        (rows_bin, cols_bin), adc_counts)
                        if T == len(pe):
                            break
                        if len(pe) - T < AGLAEfunction.PASS_SWITCH_MIN_EVENTS and not fin:
                            carry = d[s[i0 + T] - 1:]   # changement de passe pas encore confirmé : relu au bloc suivant
                            break
                        # Nouvelle passe = passe la plus fréquente juste après T
                        p_next = pe[T:T + 2000]
                        p_next = p_next[p_next > cur_pass]
                        if len(p_next) == 0:   # ne restent que des événements de passes déjà écrites
                            n_evt_rejected += len(pe) - T
                            break
                        new_pass = int(np.bincount(p_next).argmax())

                        progress = int(nb_read / size_data * 100)
                        print(f"progress: {progress} %")
                        log.info("Line %s / %s written, progress: %s%%", cur_pass, nb_pass_y - 1, progress)
                        write_pass(cur_pass)
                        for q in range(cur_pass + 1, new_pass):
                            log.warning("Passe %s sans événement : écrite à zéro", q)
                            write_pass(q)
                        cur_pass = new_pass
                        print(f"{cur_pass + 1} // {nb_pass_y}")
                        i0 += T

                if fin:
                    print("\n End LST file found")
                    log.info("End LST file found at read total : %s / %s ", nb_read, size_data)
                if cur_pass < nb_pass_y:
                    write_pass(cur_pass)   # dernière passe (éventuellement incomplète si l'acquisition a été arrêtée)
                    log.info("Line %s / %s written (last)", cur_pass, nb_pass_y - 1)
            finally:
                write_queue.put(None)   # fin du thread d'écriture (après les passes en attente)
                writer_thread.join()
        if writer_errors:
            raise writer_errors[0]

        # Bilan des détecteurs trouvés dans les données
        detectes = ", ".join(f"{ret_adc_name(adc)} (ADC {adc}) : {adc_counts[adc]}" for adc in sorted(adc_counts))
        print("Détecteurs avec données :", detectes)
        log.info("Détecteurs avec données : %s", detectes)
        for bit in range(16):
            if (bits_vus >> bit) & 1 and bit not in (ADC_X, ADC_Y) and bit not in adc_nch:
                log.warning("ADC %s : événements présents mais non extrait (ADC ignoré ou non géré)", bit)
                print(f"ATTENTION : ADC {bit} a des événements mais n'est pas extrait")

        # Temps réel d'acquisition = nb de tops d'horloge ; écrit dans les attributs globaux par write_hdf5_metadata
        dict_para_global["acquisition time (sec.)"] = n_ticks
        log.info("Temps d'acquisition (tops d'horloge du LST) : %s s", n_ticks)
        msg = (f"Evénements : {n_evt} | hors carte : {n_evt_out} | rejetés (Y hors passe) : {n_evt_rejected} | "
               f"temps d'acquisition : {n_ticks} s | "
               f"passes écrites : {min(cur_pass + 1, nb_pass_y)} / {nb_pass_y} | {perf_counter() - t_start:.1f} s")
        print(msg)
        log.info(msg)


                # if nb_adc_not_found < 9: # RBS, RBS135, RBS150, Gamma20 et Gamma70 peuvent être éteins
                #     for num_line_adc in range(12):
                #         if num_line_adc == 1 or num_line_adc == ADC_X or num_line_adc == ADC_Y or num_line_adc == 55: continue
                #         adc2read = num_line_adc + 1
                #         detector = ret_adc_name(num_line_adc)
                #         if num_line_adc <= 4 :
                #             data = cube_one_pass_pixe[num_line_adc]
                #         elif num_line_adc == 5 or num_line_adc == 6 or num_line_adc == 7:
                #             data = cube_one_pass_rbs[num_line_adc-5]
                #         elif num_line_adc == 10 or num_line_adc == 11:
                #             data = cube_one_pass_gamma[num_line_adc-10]

                #         AGLAEfunction.feed_hdf5_map(data, path_lst, detector, num_pass_y)

                #     AGLAEfunction.create_combined_pixe(cube_one_pass_pixe,path_lst,num_pass_y)
                

                # print("\n")



def getSize(fileobject):
    fileobject.seek(0,2) # move the cursor to the end of the file
    size = fileobject.tell()
    return size
                        
def ret_num_adc(detector):
   switcher = {
                "LE0":  0b0000000000010000, #2A
                "HE1":  0b0000000000000001,
                "HE2":  0b0000000000000010,
                "HE3":  0b0000000000000100,
                "HE4":  0b0000000000001000,
                "HE10": 0b0000000000001111,
                "HE11": 0b0000000000000011,
                "HE12": 0b0000000000001100,
                "HE13": 0b0000000000000111,
                "RBS" : 0b0000000010000000, #2D
                "GAMMA": 0b0000000000100000, #2B
                            }
   return switcher.get(detector)

def ret_adc_name(num_adc):
   switcher = {
               0: "X1",
               1: "X2",
               2: "X3",
               3: "X4",
               4: "X0",  # 2A
               5: "RBS",
               6: "RBS135",
               7: "RBS150",
               8: "Coord_X",
               9: "Coord_Y",
               10: "GAMMA20",
               11: "GAMMA70",
               12: "X12",
               13: "X13",
               14: "X14",
               23: "X23",
               134:"X134",
               34: "X34",
                            }
   return switcher.get(num_adc)

def ret_range_bytes(val):
    """Donne n°bits max pour valeur"""
    for bits in range(16):
        if val & (0b0000000000000001 << bits):
            nombre_bytes = bits
    return  2**(nombre_bytes+1) - 1



class ThreadReadLst(QThread):

    valueChanged = pyqtSignal(int)

    def __init__(self,path):
        self.path = path
        self.detector = "LE0"

    # Create a counter thread


    def run(self):

        # pathlst = "C:\\Dev\\PyPIX\\Data\\26jul0068.lst" #26jul0068.lst
        pathlst1 = self.path
        tmpheader = ""
       # MyResultat = list()
        header1 = list()
        sizeX = 1
        sizeY = 1
        print("toto")
        print(pathlst1)
        fin_header = False
        t=0
        with open(pathlst1, "rb") as file_lst:

            while fin_header == False: #tmpheader != b'[LISTDATA]\r\n':
                tmpheader = file_lst.readline()
                t+=1
                # Map size:1280,1280,64,64,0,2564,100000
                if "Map size" in str(tmpheader):
                    para = str.split(str(tmpheader), sep=':')
                    para = str.split(para[1], sep=",")
                header1.append(tmpheader)
                fin_header = tmpheader == b'[LISTDATA]\r\n' or tmpheader == b'[LISTDATA]\n' or t > 5000
                
            print(header1)
            print(para[0], para[1], para[2], para[3])
            sizeX = int(para[0]) / int(para[2])
            sizeY = int(para[1]) / int(para[3])
            sizeX = int(sizeX)
            sizeY = int(sizeY)
            print(sizeY)
            print(sizeX)
            adcnum = []
            cube = np.zeros((sizeX, sizeY, 2048), 'u4')

            # for i in range (0,50):
            val = b'\xff\xff\xff\xff'
            lstcontent = file_lst.read()
            ind1 = 0
            nrows = 0
            ncolumns = 0

            # MainPage.progress.setRange(1,len(lstcontent) -22000000)

            while ind1 < len(lstcontent) - 22000000:

                try:
                    # val = file_lst.read(4)
                    val = lstcontent[ind1:ind1 + 4]
                    ind1 += 4
                except:
                    val = b'\xff\xff\xff\xff'
                    # QtCore.QCoreApplication.processEvents()
                    # MainPage.progress.setValue(ind1)

                if val == b'\xff\xff\xff\xff':
                    # val = file_lst.read(4)
                    val = lstcontent[ind1:ind1 + 4]
                    ind1 += 4
                    text = "Events"
                    self.valueChanged.emit(int(100/len(lstcontent)*ind1))

                val3 = int.from_bytes(val, byteorder='little', signed=False)
                low1 = val3 & 0xFFFF
                hight1 = int(val3 >> 16)

                if 0x4000 == hight1:
                    text = "Valeur tempo"
                    tempo = low1
                if 0xFFFF == low1:
                    text = "Valeur channel"
                    channel = hight1

                if 0x8000 == hight1:
                    text = "TAG ADC"
                    adc = low1
                    adcnum = []
                    channel_num = []
                    for bits in range(8):
                        if adc & (0b00000001 << bits):
                            adcnum.append(bits)
                    if len(adcnum) % 2 == 1:  # & len(adcnum) > 1:
                        # toto = file_lst.read(2) #Nb croissa nte ADC !!
                        val = lstcontent[ind1:ind1 + 2]
                        ind1 += 2

                    for f in adcnum:
                        val_lue = lstcontent[ind1:ind1 + 2]
                        ind1 += 2
                        # val_lue = file_lst.read(2)

                        if f != 4 and f != 5: channel_num.append(int.from_bytes(val_lue, byteorder='little', signed=False))
                        if f == 4: nrows = int.from_bytes(val_lue, byteorder='little', signed=False)  # Valeur X
                        if f == 5: ncolumns = int.from_bytes(val_lue, byteorder='little', signed=False)
                    for c in channel_num:
                        if (c < 2048) & (nrows < 20) & (ncolumns < 20):
                            cube[nrows, ncolumns, c] += 1

            AGLAEfunction.write_hdf5(cube, self.path, self.detector)
